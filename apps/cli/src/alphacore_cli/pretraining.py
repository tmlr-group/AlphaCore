"""Megatron command presentation; Hebe owns native pretraining behavior."""

import importlib
import time

_PROGRAM_START_TIME = time.time()


def extra_args(parser):
    """AlphaHebe-specific Megatron args — the pluggable component selectors."""
    group = parser.add_argument_group(title="alphahebe")
    group.add_argument(
        "--arch",
        type=str,
        default="gpt",
        help="Model architecture: a registry name ('gpt', 'example_custom') or "
        "'custom:<module>:<Class>' (a BaseModelBuilder subclass). See archs/.",
    )
    group.add_argument(
        "--dataset",
        type=str,
        default=None,
        help="Dataset provider: 'gpt_mmap' (real corpus; --data-path) or 'mock' (--mock-data), "
        "or 'custom:<module>:<Class>'. Default: 'mock' if --mock-data else 'gpt_mmap'.",
    )
    group.add_argument(
        "--forward",
        type=str,
        default="causal_lm",
        help="Forward-step component (default 'causal_lm'), or 'custom:<module>:<Class>'.",
    )
    group.add_argument(
        "--diff-mask-id",
        type=int,
        default=None,
        help="[masked_diffusion only] token id used as [MASK] for corruption. "
        "Required when --forward masked_diffusion.",
    )
    group.add_argument(
        "--diff-t-min",
        type=float,
        default=1e-3,
        help="[masked_diffusion] lower bound of the diffusion timestep t~U(t_min, t_max).",
    )
    group.add_argument(
        "--diff-t-max",
        type=float,
        default=0.999,
        help="[masked_diffusion] upper bound of the timestep (keep <1 to bound the 1/t weight).",
    )
    return parser


def main_entry():
    provider = importlib.import_module("alphahebe.integrations.megatron.main_pretrain")
    if getattr(provider, "PRETRAINING_API_VERSION", None) != 1:
        raise RuntimeError("Pretraining requires Hebe pretraining API version 1.")
    return provider.main_entry(
        extra_args_provider=extra_args, program_start_time=_PROGRAM_START_TIME
    )


def main():
    return main_entry()


if __name__ == "__main__":
    main()
