"""
test_train_args.py
===================
Tests dynamic parameter resolution for SFTTrainer and SFTConfig.
"""
import inspect
import unittest


class MockSFTConfigOld:
    def __init__(self, output_dir, evaluation_strategy=None, **kwargs):
        self.output_dir = output_dir
        self.evaluation_strategy = evaluation_strategy
        self.kwargs = kwargs


class MockSFTConfigNew:
    def __init__(
        self,
        output_dir,
        eval_strategy=None,
        dataset_num_proc=None,
        max_seq_length=None,
        max_length=None,
        eos_token="<EOS_TOKEN>",
        dataset_kwargs=None,
        remove_unused_columns=True,
        **kwargs,
    ):
        self.output_dir = output_dir
        self.eval_strategy = eval_strategy
        self.dataset_num_proc = dataset_num_proc
        self.max_seq_length = max_seq_length
        self.max_length = max_length
        self.eos_token = eos_token
        self.dataset_kwargs = dataset_kwargs
        self.remove_unused_columns = remove_unused_columns
        self.kwargs = kwargs


class MockSFTTrainerOld:
    def __init__(self, model, tokenizer=None, train_dataset=None, eval_dataset=None, max_seq_length=None, args=None, **kwargs):
        self.model = model
        self.tokenizer = tokenizer
        self.args = args


class MockSFTTrainerNew:
    def __init__(self, model, processing_class=None, train_dataset=None, eval_dataset=None, args=None, eos_token=None, **kwargs):
        self.model = model
        self.processing_class = processing_class
        self.args = args
        self.eos_token = eos_token


class MockTokenizer:
    eos_token = "<|im_end|>"


def resolve_args(config_cls, trainer_cls, out_dir="out"):
    tokenizer = MockTokenizer()
    config_params = inspect.signature(config_cls.__init__).parameters
    trainer_params = inspect.signature(trainer_cls.__init__).parameters

    config_kwargs = {"output_dir": out_dir}
    sft_extra_kwargs = {}

    if "eval_strategy" in config_params:
        config_kwargs["eval_strategy"] = "steps"
    elif "evaluation_strategy" in config_params:
        config_kwargs["evaluation_strategy"] = "steps"

    if "dataset_kwargs" in config_params:
        config_kwargs["dataset_kwargs"] = {"skip_prepare_dataset": True}
    elif "dataset_num_proc" in config_params:
        config_kwargs["dataset_num_proc"] = 1
    elif "dataset_num_proc" in trainer_params:
        sft_extra_kwargs["dataset_num_proc"] = 1

    if "remove_unused_columns" in config_params:
        config_kwargs["remove_unused_columns"] = False

    if "max_seq_length" in config_params:
        config_kwargs["max_seq_length"] = 2048
    elif "max_seq_length" in trainer_params:
        sft_extra_kwargs["max_seq_length"] = 2048

    if "eos_token" in config_params:
        config_kwargs["eos_token"] = tokenizer.eos_token
    if "eos_token" in trainer_params:
        sft_extra_kwargs["eos_token"] = tokenizer.eos_token

    if "processing_class" in trainer_params:
        sft_extra_kwargs["processing_class"] = tokenizer
    else:
        sft_extra_kwargs["tokenizer"] = tokenizer

    config_obj = config_cls(**config_kwargs)
    trainer_obj = trainer_cls(model="model_obj", args=config_obj, **sft_extra_kwargs)
    return config_obj, trainer_obj


class TestTrainArgs(unittest.TestCase):
    def test_old_signatures(self):
        cfg, trainer = resolve_args(MockSFTConfigOld, MockSFTTrainerOld)
        self.assertEqual(trainer.tokenizer.eos_token, "<|im_end|>")
        self.assertEqual(cfg.evaluation_strategy, "steps")

    def test_new_signatures(self):
        cfg, trainer = resolve_args(MockSFTConfigNew, MockSFTTrainerNew)
        self.assertEqual(trainer.processing_class.eos_token, "<|im_end|>")
        self.assertEqual(cfg.eval_strategy, "steps")
        self.assertEqual(cfg.max_seq_length, 2048)
        self.assertEqual(cfg.eos_token, "<|im_end|>")
        self.assertEqual(trainer.eos_token, "<|im_end|>")
        self.assertEqual(cfg.dataset_kwargs, {"skip_prepare_dataset": True})
        self.assertFalse(cfg.remove_unused_columns)


if __name__ == "__main__":
    unittest.main()
