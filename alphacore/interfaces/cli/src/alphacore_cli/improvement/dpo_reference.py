"""Prepare frozen-reference completion log-probabilities for offline DPO."""

import argparse
import json


def _json_object(value: str) -> dict:
    """Parse a command-line JSON object for chat-template options."""

    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise argparse.ArgumentTypeError(f"invalid JSON object: {exc.msg}") from exc
    if not isinstance(parsed, dict):
        raise argparse.ArgumentTypeError("value must be a JSON object")
    return parsed


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Precompute reference log-probabilities for offline DPO"
    )
    parser.add_argument("--input", required=True, help="Input prompt/chosen/rejected parquet")
    parser.add_argument(
        "--output", required=True, help="Output parquet with reference log-probability columns"
    )
    parser.add_argument(
        "--model",
        required=True,
        help="Local full-safetensors checkpoint directory or HuggingFace reference model ID",
    )
    parser.add_argument(
        "--revision",
        default=None,
        help="Immutable 40-hex model/tokenizer commit (required for a remote model ID)",
    )
    parser.add_argument(
        "--batch-size", type=int, default=4, help="Preference pairs per forward batch"
    )
    parser.add_argument("--max-length", type=int, default=2048)
    parser.add_argument("--truncation", choices=["error", "left", "right"], default="error")
    parser.add_argument("--prompt-key", default="prompt")
    parser.add_argument("--chosen-key", default="chosen")
    parser.add_argument("--rejected-key", default="rejected")
    parser.add_argument(
        "--apply-chat-template-kwargs",
        type=_json_object,
        default={},
        help="JSON object forwarded to tokenizer.apply_chat_template",
    )
    parser.add_argument("--trust-remote-code", action="store_true")
    parser.add_argument(
        "--device", default=None, help="Default: cuda when available, otherwise cpu"
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    from .._hebe_provider import operation

    prepare_reference_cache = operation("prepare_reference_cache")

    options = vars(args).copy()
    options["input_path"] = options.pop("input")
    options["output_path"] = options.pop("output")
    options["model_path"] = options.pop("model")
    return prepare_reference_cache(**options)


if __name__ == "__main__":
    main()
