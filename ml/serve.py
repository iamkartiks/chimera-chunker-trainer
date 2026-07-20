"""
serve.py
========
FastAPI inference server for the fine-tuned Maya chunker LoRA.

Loads via Unsloth (same stack as train.py) so it works on 8 GB GPUs without
vLLM. Optional outlines/vLLM path remains as a secondary backend.

Mock mode is OFF by default — pass ``--allow-mock`` only for plumbing tests.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any

os.environ.setdefault("PYTORCH_ALLOC_CONF", "expandable_segments:True")

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("serve")

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import uvicorn

SYSTEM_PROMPT = (
    "You are a CAS chunking pipeline engineer. Analyze the stripped Maya ASCII "
    "schema and provide a JSON response containing the regex rule required to "
    "inject a boundary just before the node declaration."
)

DEFAULT_BASE_MODEL = "unsloth/Qwen2.5-1.5B-Instruct-bnb-4bit"

# Backend state
_backend: str = "none"  # "unsloth" | "outlines" | "mock" | "none"
_model = None
_tokenizer = None
_outlines_generator = None
_allow_mock = False

app = FastAPI(title="DCC Chunker Rule Inference Server")


class ProposeRequest(BaseModel):
    schema_window: str
    n: int = 3


def _extract_json_object(text: str) -> dict[str, Any]:
    """Parse the first JSON object from a model response."""
    text = text.strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass

    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        raise ValueError(f"No JSON object in model output: {text[:200]!r}")
    obj = json.loads(match.group(0))
    if not isinstance(obj, dict):
        raise ValueError("Parsed JSON is not an object")
    return obj


def _normalize_rule(rule: dict[str, Any]) -> dict[str, Any]:
    required = ("target_node", "recommended_regex", "rationale")
    missing = [k for k in required if k not in rule or not rule[k]]
    if missing:
        raise ValueError(f"Rule missing fields: {missing}")
    return {
        "target_node": str(rule["target_node"]),
        "recommended_regex": str(rule["recommended_regex"]),
        "rationale": str(rule["rationale"]),
    }


def _heuristic_rules_from_window(schema_window: str, n: int) -> list[dict[str, Any]]:
    """Deterministic createNode → regex candidates (same idea as derive_ground_truth)."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line in schema_window.splitlines():
        m = re.match(r"\s*createNode\s+(\w+)\b", line)
        if not m:
            continue
        node = m.group(1)
        if node in seen:
            continue
        seen.add(node)
        out.append(
            {
                "target_node": node,
                "recommended_regex": rf"^\s*createNode\s+{re.escape(node)}\b",
                "rationale": f"Heuristic boundary before {node} (LLM unavailable or invalid JSON).",
            }
        )
        if len(out) >= n:
            break
    return out


def _truncate_window(schema_window: str, max_chars: int = 2400) -> str:
    """Keep prompt under the trained max_seq_length budget."""
    text = schema_window.strip()
    if len(text) <= max_chars:
        return text
    # Prefer the end of the window (closer to the anomaly line).
    return text[-max_chars:]


def _propose_unsloth(schema_window: str, n: int) -> list[dict[str, Any]]:
    assert _model is not None and _tokenizer is not None
    # pyrefly: ignore [missing-import]
    import torch

    window = _truncate_window(schema_window)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": window},
    ]
    prompt = _tokenizer.apply_chat_template(
        messages,
        tokenize=False,
        add_generation_prompt=True,
    )

    out: list[dict[str, Any]] = []
    # One solid greedy decode first — cheaper and more stable on 8 GB.
    temps = [0.0] + [t for t in (0.2, 0.4) if n > 1][: max(0, n - 1)]
    for temp in temps[:n]:
        try:
            inputs = _tokenizer(
                prompt,
                return_tensors="pt",
                truncation=True,
                max_length=480,
            )
            inputs = {k: v.to(_model.device) for k, v in inputs.items()}
            gen_kwargs: dict[str, Any] = {
                "max_new_tokens": 192,
                "pad_token_id": _tokenizer.pad_token_id or _tokenizer.eos_token_id,
                "eos_token_id": _tokenizer.eos_token_id,
            }
            if temp <= 0.0:
                gen_kwargs["do_sample"] = False
            else:
                gen_kwargs["do_sample"] = True
                gen_kwargs["temperature"] = temp
                gen_kwargs["top_p"] = 0.9

            with torch.inference_mode():
                # pyrefly: ignore [missing-attribute]
                tokens = _model.generate(**inputs, **gen_kwargs)
            new_tokens = tokens[0][inputs["input_ids"].shape[-1] :]
            text = _tokenizer.decode(new_tokens, skip_special_tokens=True)
            rule = _normalize_rule(_extract_json_object(text))
            # Dedup identical regexes across temperatures.
            if any(r["recommended_regex"] == rule["recommended_regex"] for r in out):
                continue
            out.append(rule)
        except torch.cuda.OutOfMemoryError:
            log.error("CUDA OOM during generate — clearing cache and stopping")
            torch.cuda.empty_cache()
            break
        except Exception as e:
            log.warning("Generation failed (temp=%.1f): %s", temp, e)
        finally:
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
    return out


def _propose_outlines(schema_window: str, n: int) -> list[dict[str, Any]]:
    assert _outlines_generator is not None
    out: list[dict[str, Any]] = []
    prompt = f"{SYSTEM_PROMPT}\n\nSCHEMA:\n{_truncate_window(schema_window)}"
    for temp in [0.0, 0.2, 0.4, 0.6, 0.8][:n]:
        rule_str = _outlines_generator(
            prompt,
            sampling_params={"temperature": temp, "max_tokens": 256, "seed": 42},
        )
        if isinstance(rule_str, str):
            rule = json.loads(rule_str)
        else:
            rule = rule_str
        out.append(_normalize_rule(rule))
    return out


def _propose_mock(schema_window: str, n: int) -> list[dict[str, Any]]:
    rules = _heuristic_rules_from_window(schema_window, n)
    if not rules:
        raise HTTPException(
            status_code=400,
            detail="Mock mode: no createNode in schema_window (refusing mockPluginNode).",
        )
    for r in rules:
        r["rationale"] = r["rationale"].replace("LLM unavailable or invalid JSON.", "mock/heuristic mode.")
    return rules


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "backend": _backend}


@app.post("/propose")
def propose_endpoint(req: ProposeRequest) -> list[dict[str, Any]]:
    if not req.schema_window.strip():
        raise HTTPException(status_code=400, detail="schema_window is empty")

    has_maya = bool(re.search(r"createNode\s+\w+", req.schema_window))
    if not has_maya:
        # Common when anomalies.parquet includes non-.ma diffs (configs, scripts).
        log.warning(
            "schema_window has no createNode (len=%d). Skipping LLM; returning empty.",
            len(req.schema_window),
        )
        raise HTTPException(
            status_code=422,
            detail="schema_window is not Maya ASCII (no createNode). Skip this anomaly.",
        )

    rules: list[dict[str, Any]] = []
    try:
        if _backend == "unsloth":
            rules = _propose_unsloth(req.schema_window, req.n)
        elif _backend == "outlines":
            rules = _propose_outlines(req.schema_window, req.n)
        elif _backend == "mock" and _allow_mock:
            rules = _propose_mock(req.schema_window, req.n)
        else:
            raise HTTPException(
                status_code=503,
                detail=(
                    "No model loaded. Start serve.py with a valid --model-dir LoRA adapter, "
                    "or pass --allow-mock for plumbing tests only."
                ),
            )
    except HTTPException:
        raise
    except Exception as e:
        log.exception("Inference failed")
        rules = []

    if not rules:
        # Fall back to deterministic createNode heuristics so sandbox can still run.
        rules = _heuristic_rules_from_window(req.schema_window, req.n)
        if rules:
            log.warning("LLM produced no valid JSON — using %d heuristic rule(s)", len(rules))
        else:
            raise HTTPException(
                status_code=500,
                detail="Model returned no valid JSON and no createNode heuristics found",
            )
    return rules


def _resolve_base_model(model_dir: Path) -> str:
    cfg_path = model_dir / "adapter_config.json"
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            base = cfg.get("base_model_name_or_path")
            if base:
                return str(base)
        except Exception as e:
            log.warning("Could not read adapter_config.json: %s", e)
    return DEFAULT_BASE_MODEL


def _load_unsloth(model_dir: Path, max_seq_length: int) -> bool:
    global _backend, _model, _tokenizer
    try:
        # pyrefly: ignore [missing-import]
        from unsloth import FastLanguageModel
        # pyrefly: ignore [missing-import]
        from unsloth.chat_templates import get_chat_template
    except ImportError:
        log.warning("Unsloth not installed.")
        return False

    if not model_dir.exists():
        log.error("Model dir not found: %s", model_dir)
        return False

    base = _resolve_base_model(model_dir)
    log.info("Loading base model %s + LoRA from %s ...", base, model_dir)
    try:
        model, tokenizer = FastLanguageModel.from_pretrained(
            model_name=base,
            max_seq_length=max_seq_length,
            load_in_4bit=True,
        )
        # peft load of adapter weights
        # pyrefly: ignore [missing-import]
        from peft import PeftModel

        model = PeftModel.from_pretrained(model, str(model_dir))
        tokenizer = get_chat_template(tokenizer, chat_template="qwen-2.5")
        if tokenizer.pad_token is None:
            tokenizer.pad_token = tokenizer.eos_token
            tokenizer.pad_token_id = tokenizer.eos_token_id
        FastLanguageModel.for_inference(model)

        _model = model
        _tokenizer = tokenizer
        _backend = "unsloth"
        log.info("Unsloth LoRA backend ready.")
        return True
    except Exception as e:
        log.error("Failed to load Unsloth LoRA: %s", e)
        return False


def _load_outlines(model_dir: Path) -> bool:
    global _backend, _outlines_generator
    try:
        # pyrefly: ignore [missing-import]
        from outlines import models, generate
    except ImportError:
        return False

    schema_path = HERE / "rules_schema.json"
    if not schema_path.exists():
        schema_path = Path("ruleset/rule_schema.json")
    if not schema_path.exists():
        log.warning("No rules_schema.json for outlines backend.")
        return False

    try:
        log.info("Loading outlines/vLLM from %s ...", model_dir)
        llm = models.vllm(str(model_dir), dtype="bfloat16", max_model_len=4096)
        schema = schema_path.read_text(encoding="utf-8")
        _outlines_generator = generate.json(llm, schema)
        _backend = "outlines"
        log.info("Outlines backend ready.")
        return True
    except Exception as e:
        log.error("Failed to load outlines backend: %s", e)
        return False


def main() -> None:
    global _backend, _allow_mock

    ap = argparse.ArgumentParser(description="Serve the CDC rule generator LLM.")
    ap.add_argument("--model-dir", default="models/maya_chunker_lora/final")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--max-seq-length", type=int, default=512)
    ap.add_argument(
        "--allow-mock",
        action="store_true",
        help="Allow fake proposals if no model loads (plumbing only).",
    )
    ap.add_argument(
        "--backend",
        choices=("auto", "unsloth", "outlines"),
        default="auto",
        help="Inference backend (default: try Unsloth, then outlines).",
    )
    args = ap.parse_args()
    _allow_mock = args.allow_mock
    model_dir = Path(args.model_dir)

    loaded = False
    if args.backend in ("auto", "unsloth"):
        loaded = _load_unsloth(model_dir, args.max_seq_length)
    if not loaded and args.backend in ("auto", "outlines"):
        loaded = _load_outlines(model_dir)

    if not loaded:
        if _allow_mock:
            _backend = "mock"
            log.warning("No real model loaded — MOCK mode enabled (--allow-mock).")
        else:
            log.error(
                "Could not load LoRA from %s. Fix the path / install Unsloth, "
                "or pass --allow-mock for plumbing only.",
                model_dir,
            )
            sys.exit(1)

    log.info("Starting FastAPI on http://%s:%d  backend=%s", args.host, args.port, _backend)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
