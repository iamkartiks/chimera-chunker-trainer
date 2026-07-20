"""
train.py
========
QLoRA fine-tune for the Maya chunker rule compiler (Unsloth + SFTTrainer).

Expects chat-style JSONL from sanitize.py::
  {"messages": [{"role": "system"|"user"|"assistant", "content": "..."}, ...]}

Defaults are tuned for Quadro RTX 4000 (8 GB) with desktop/PCoIP running.

Example::
  export PYTORCH_ALLOC_CONF=expandable_segments:True
  python train.py --train data/train.jsonl --val data/val.jsonl
  python train.py --model-size 1.5b --max-seq-length 512 --skip-eval
"""
from __future__ import annotations

import argparse
import inspect
import os
import sys
from pathlib import Path
from typing import Any

# Reduce CUDA fragmentation on tight GPUs (must be set before torch CUDA init).
os.environ.setdefault("PYTORCH_ALLOC_CONF", "expandable_segments:True")

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# pyrefly: ignore [missing-import]
from datasets import Dataset, load_dataset
# pyrefly: ignore [missing-import]
from transformers import TrainingArguments
# pyrefly: ignore [missing-import]
from trl import SFTTrainer
# pyrefly: ignore [missing-import]
from unsloth import FastLanguageModel
# pyrefly: ignore [missing-import]
from unsloth.chat_templates import get_chat_template

try:
    # pyrefly: ignore [missing-import]
    from trl import SFTConfig as _SFTConfig
except ImportError:
    _SFTConfig = None

MODEL_IDS = {
    "1.5b": "unsloth/Qwen2.5-1.5B-Instruct-bnb-4bit",
    "3b": "unsloth/Qwen2.5-3B-Instruct-bnb-4bit",
}


class _UnslothCompatibleSFTTrainer(SFTTrainer):
    """
    TRL ``SFTTrainer`` tries to log token entropy from ``outputs.logits``.

    Unsloth omits logits by default (``EmptyLogits`` placeholder) to save VRAM, so
    entropy logging raises ``TypeError: 'function' object is not subscriptable``.
    Training only needs the loss — skip TRL's entropy/accuracy metrics block.
    """

    def compute_loss(self, model, inputs, return_outputs=False, num_items_in_batch=None):
        inputs.pop("_prediction_loss_only", None)
        inputs["use_cache"] = False
        return super(SFTTrainer, self).compute_loss(
            model,
            inputs,
            return_outputs=return_outputs,
            num_items_in_batch=num_items_in_batch,
        )


def _prepare_dataset_in_process(ds: Dataset, tokenizer, max_seq_length: int) -> Dataset:
    """
    Format chat messages and tokenize entirely in the main process.

    TRL's ``SFTTrainer`` calls ``dataset.map(num_proc=...)`` inside
    ``_prepare_dataset``, which pickles the Unsloth tokenizer and fails with
    ``cannot pickle 'ConfigModuleInstance'``. We pre-tokenize here and pass
    ``skip_prepare_dataset=True`` so the trainer skips that path.
    """
    input_ids: list[list[int]] = []
    attention_mask: list[list[int]] = []
    eos = tokenizer.eos_token or ""

    for messages in ds["messages"]:
        text = tokenizer.apply_chat_template(
            messages,
            tokenize=False,
            add_generation_prompt=False,
        )
        if eos and not text.endswith(eos):
            text += eos

        encoded = tokenizer(
            text,
            truncation=True,
            max_length=max_seq_length,
            padding=False,
        )
        input_ids.append(encoded["input_ids"])
        attention_mask.append(encoded["attention_mask"])

    return Dataset.from_dict(
        {
            "input_ids": input_ids,
            "attention_mask": attention_mask,
        }
    )


def _build_training_config(
    *,
    tokenizer,
    max_seq_length: int,
    with_eval: bool,
    out_dir: Path,
    batch_size: int,
    grad_accum: int,
    epochs: float,
    learning_rate: float,
) -> Any:
    """
    Build TRL ``SFTConfig`` when available, else ``TrainingArguments``.

    Mirrors the resolution logic in ``tests/test_train_args.py``.
    """
    ConfigCls = _SFTConfig if _SFTConfig is not None else TrainingArguments
    params = inspect.signature(ConfigCls.__init__).parameters

    kwargs: dict[str, Any] = {
        "output_dir": str(out_dir),
        "per_device_train_batch_size": batch_size,
        "gradient_accumulation_steps": grad_accum,
        "num_train_epochs": epochs,
        "learning_rate": learning_rate,
        "warmup_ratio": 0.05,
        "lr_scheduler_type": "cosine",
        "fp16": True,
        "logging_steps": 10,
        "seed": 42,
        "report_to": "none",
    }

    if with_eval:
        if "eval_strategy" in params:
            kwargs["eval_strategy"] = "steps"
        elif "evaluation_strategy" in params:
            kwargs["evaluation_strategy"] = "steps"
        kwargs["eval_steps"] = 100
        kwargs["save_strategy"] = "steps"
        kwargs["save_steps"] = 200
        kwargs["save_total_limit"] = 3
        kwargs["load_best_model_at_end"] = True
        kwargs["metric_for_best_model"] = "eval_loss"
    else:
        kwargs["save_strategy"] = "epoch"
        kwargs["save_total_limit"] = 2

    # Dataset is pre-tokenized; tell TRL not to call dataset.map() (pickle failure).
    if "dataset_kwargs" in params:
        kwargs["dataset_kwargs"] = {"skip_prepare_dataset": True}

    if "remove_unused_columns" in params:
        kwargs["remove_unused_columns"] = False

    if "max_seq_length" in params:
        kwargs["max_seq_length"] = max_seq_length
    elif "max_length" in params:
        kwargs["max_length"] = max_seq_length

    if "eos_token" in params and tokenizer.eos_token is not None:
        kwargs["eos_token"] = tokenizer.eos_token

    # Unsloth fused CE + TRL chunked_nll both patch forward; plain nll is safest here.
    if "loss_type" in params:
        kwargs["loss_type"] = "nll"

    return ConfigCls(**kwargs)


def _build_sft_trainer(
    *,
    model,
    tokenizer,
    train_dataset: Dataset,
    eval_dataset: Dataset | None,
    max_seq_length: int,
    training_config: Any,
) -> _UnslothCompatibleSFTTrainer:
    """Construct ``SFTTrainer`` for old or new TRL signatures."""
    trainer_params = inspect.signature(SFTTrainer.__init__).parameters

    trainer_kwargs: dict[str, Any] = {
        "model": model,
        "train_dataset": train_dataset,
        "args": training_config,
    }

    if eval_dataset is not None:
        trainer_kwargs["eval_dataset"] = eval_dataset

    if "processing_class" in trainer_params:
        trainer_kwargs["processing_class"] = tokenizer
    elif "tokenizer" in trainer_params:
        trainer_kwargs["tokenizer"] = tokenizer

    if "max_seq_length" in trainer_params:
        trainer_kwargs["max_seq_length"] = max_seq_length
    elif "max_length" in trainer_params:
        trainer_kwargs["max_length"] = max_seq_length

    if "packing" in trainer_params:
        trainer_kwargs["packing"] = False

    if "eos_token" in trainer_params and tokenizer.eos_token is not None:
        trainer_kwargs["eos_token"] = tokenizer.eos_token

    return _UnslothCompatibleSFTTrainer(**trainer_kwargs)


def main() -> None:
    ap = argparse.ArgumentParser(description="Fine-tune Qwen for Maya CDC rule compilation.")
    ap.add_argument("--train", default="data/train.jsonl", help="Path to train JSONL.")
    ap.add_argument("--val", default="data/val.jsonl", help="Path to validation JSONL.")
    ap.add_argument(
        "--out-dir",
        default="models/maya_chunker_lora/final",
        help="Directory for the final LoRA adapter + tokenizer.",
    )
    ap.add_argument(
        "--model-size",
        choices=sorted(MODEL_IDS),
        default="1.5b",
        help="Base model size. Default 1.5b (fits 8 GB).",
    )
    ap.add_argument("--max-seq-length", type=int, default=512)
    ap.add_argument("--batch-size", type=int, default=1)
    ap.add_argument("--grad-accum", type=int, default=16)
    ap.add_argument("--lora-r", type=int, default=8)
    ap.add_argument("--epochs", type=float, default=3.0)
    ap.add_argument(
        "--skip-eval",
        action="store_true",
        help="Skip validation during training (saves VRAM).",
    )
    ap.add_argument("--learning-rate", type=float, default=2e-4)
    args = ap.parse_args()

    model_name = MODEL_IDS[args.model_size]
    max_seq = args.max_seq_length
    lora_alpha = max(args.lora_r * 2, 1)
    checkpoint_dir = Path(args.out_dir).parent / "checkpoints"

    print(
        f"Model: {model_name}  max_seq={max_seq}  batch={args.batch_size}  "
        f"grad_accum={args.grad_accum}  lora_r={args.lora_r}  skip_eval={args.skip_eval}"
    )

    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=model_name,
        max_seq_length=max_seq,
        load_in_4bit=True,
    )
    tokenizer = get_chat_template(tokenizer, chat_template="qwen-2.5")
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
        tokenizer.pad_token_id = tokenizer.eos_token_id

    target_modules = (
        ["q_proj", "v_proj"]
        if args.lora_r <= 4
        else [
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
        ]
    )

    model = FastLanguageModel.get_peft_model(
        model,
        r=args.lora_r,
        lora_alpha=lora_alpha,
        lora_dropout=0.05,
        target_modules=target_modules,
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=42,
    )

    print(f"Loading datasets: train={args.train}, val={args.val}...")
    train_ds = load_dataset("json", data_files=args.train, split="train")
    train_ds = _prepare_dataset_in_process(train_ds, tokenizer, max_seq)

    eval_ds = None
    if not args.skip_eval and Path(args.val).exists():
        eval_ds = load_dataset("json", data_files=args.val, split="train")
        eval_ds = _prepare_dataset_in_process(eval_ds, tokenizer, max_seq)
    elif not args.skip_eval:
        print(f"WARNING: val file missing ({args.val}); continuing without eval.")

    training_config = _build_training_config(
        tokenizer=tokenizer,
        max_seq_length=max_seq,
        with_eval=eval_ds is not None,
        out_dir=checkpoint_dir,
        batch_size=args.batch_size,
        grad_accum=args.grad_accum,
        epochs=args.epochs,
        learning_rate=args.learning_rate,
    )

    trainer = _build_sft_trainer(
        model=model,
        tokenizer=tokenizer,
        train_dataset=train_ds,
        eval_dataset=eval_ds,
        max_seq_length=max_seq,
        training_config=training_config,
    )

    print("Starting SFT training loop...")
    trainer.train()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Saving final adapter and tokenizer to {out_dir}...")
    model.save_pretrained(str(out_dir))
    tokenizer.save_pretrained(str(out_dir))
    print("Training successfully finished.")


if __name__ == "__main__":
    main()
