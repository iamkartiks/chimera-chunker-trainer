"""
serve.py
========
FastAPI inference server using outlines and vLLM to serve the fine-tuned
Qwen 2.5 3B model with constrained JSON decoding.

Includes a mock fallback mode if vLLM / outlines or GPU are unavailable.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

# Add the repository root directory to sys.path so we can run from anywhere
HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Setup logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("serve")

# Optional imports with graceful mock fallback
has_ml_packages = False
try:
    # pyrefly: ignore [missing-import]
    from outlines import models, generate
    has_ml_packages = True
except ImportError:
    log.warning("outlines/vllm not installed or unavailable. serve.py will run in MOCK mode.")

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import uvicorn

# Global model generator reference
_generator = None
_system_prompt = (
    "You are a CAS chunking pipeline engineer. Analyze the stripped Maya ASCII "
    "schema and provide a JSON response containing the regex rule required to "
    "inject a boundary just before the node declaration."
)

app = FastAPI(title="DCC Chunker Rule Inference Server")


class ProposeRequest(BaseModel):
    schema_window: str
    n: int = 5


@app.post("/propose")
def propose_endpoint(req: ProposeRequest):
    """
    Accepts a schema window and returns a list of proposed CDC boundary rules.
    """
    if not has_ml_packages or _generator is None:
        # Mock mode fallback (useful for testing pipeline without GPU)
        import re
        # Find any node name in schema window to generate a realistic mock rule
        match = re.search(r'createNode\s+(\w+)\b', req.schema_window)
        target_node = match.group(1) if match else "mockPluginNode"
        
        mock_rule = {
            "target_node": target_node,
            "recommended_regex": rf"^\s*createNode\s+{target_node}\b",
            "rationale": f"Mock rule generated for {target_node} to stabilize CDC hashes."
        }
        return [mock_rule] * min(req.n, 5)

    try:
        out = []
        # Query generator across different temperatures/seeds if needed
        for temp in [0.0, 0.2, 0.4, 0.6, 0.8][:req.n]:
            prompt = f"{_system_prompt}\n\nSCHEMA:\n{req.schema_window}"
            rule_str = _generator(
                prompt,
                sampling_params={"temperature": temp, "max_tokens": 256, "seed": 42},
            )
            # Ensure it is parsed
            if isinstance(rule_str, str):
                rule = json.loads(rule_str)
            else:
                rule = rule_str
            out.append(rule)
        return out
    except Exception as e:
        log.error("Inference generation failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


def main() -> None:
    global _generator
    
    ap = argparse.ArgumentParser(description="Serve the CDC rule generator LLM.")
    ap.add_argument("--model-dir", default="models/maya_chunker_lora/final", help="Path to model directory.")
    ap.add_argument("--host", default="127.0.0.1", help="Host address to bind.")
    ap.add_argument("--port", type=int, default=8000, help="Port to run server on.")
    ap.add_argument("--daemon", action="store_true", help="Run uvicorn server.")
    args = ap.parse_args()

    # Load model if packages exist and mock mode not forced
    if has_ml_packages:
        try:
            log.info("Loading outlines model from %s...", args.model_dir)
            llm = models.vllm(
                args.model_dir,
                dtype="bfloat16",
                max_model_len=4096,
            )
            
            schema_path = Path(__file__).resolve().parent / "rules_schema.json"
            if not schema_path.exists():
                schema_path = Path("ruleset/rule_schema.json")
                
            with open(schema_path, encoding="utf-8") as f:
                schema = f.read()

            _generator = generate.json(llm, schema)
            log.info("Model loaded successfully.")
        except Exception as e:
            log.error("Failed to load model: %s. Falling back to MOCK mode.", e)

    log.info("Starting FastAPI server on http://%s:%d ...", args.host, args.port)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
