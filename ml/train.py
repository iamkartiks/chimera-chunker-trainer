"""
train.py
========
QLoRA training script using Unsloth and SFTTrainer to fine-tune Qwen 2.5 3B.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Add the repository root directory to sys.path so we can run from anywhere
HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# pyrefly: ignore [missing-import]
from datasets import load_dataset
# pyrefly: ignore [missing-import]
from transformers import TrainingArguments
# pyrefly: ignore [missing-import]
from trl import SFTTrainer
# pyrefly: ignore [missing-import]
from unsloth import FastLanguageModel


def main() -> None:
    ap = argparse.ArgumentParser(description="Fine-tune a Qwen model with Unsloth.")
    ap.add_argument("--train", default="data/train.jsonl", help="Path to train JSONL.")
    ap.add_argument("--val", default="data/val.jsonl", help="Path to validation JSONL.")
    ap.add_argument(
        "--out-dir",
        default="models/maya_chunker_lora/final",
        help="Target directory for final adapter model.",
    )
    args = ap.parse_args()

    # Configure model loading settings (2048 is safe for 8GB VRAM cards)
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name="unsloth/Qwen2.5-3B-Instruct-bnb-4bit",
        max_seq_length=2048,
        load_in_4bit=True,
    )

    # Attach LoRA adapters targeting projection layers
    model = FastLanguageModel.get_peft_model(
        model,
        r=16,
        lora_alpha=32,
        lora_dropout=0.05,
        target_modules=[
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
        ],
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=42,
    )

    print(f"Loading datasets: train={args.train}, val={args.val}...")
    train_ds = load_dataset("json", data_files=args.train, split="train")
    val_ds = load_dataset("json", data_files=args.val, split="train")

    trainer = SFTTrainer(
        model=model,
        tokenizer=tokenizer,
        train_dataset=train_ds,
        eval_dataset=val_ds,
        args=TrainingArguments(
            per_device_train_batch_size=2,
            gradient_accumulation_steps=8,
            num_train_epochs=3,
            learning_rate=2e-4,
            warmup_ratio=0.05,
            lr_scheduler_type="cosine",
            fp16=True,
            logging_steps=10,
            eval_strategy="steps",
            eval_steps=50,
            save_strategy="steps",
            save_steps=100,
            save_total_limit=3,
            load_best_model_at_end=True,
            metric_for_best_model="eval_loss",
            output_dir=args.out_dir,
            seed=42,
        ),
    )

    print("Starting SFT training loop...")
    trainer.train()

    print(f"Saving final adapter and tokenizer to {args.out_dir}...")
    model.save_pretrained(args.out_dir)
    tokenizer.save_pretrained(args.out_dir)
    print("Training successfully finished.")


if __name__ == "__main__":
    main()
