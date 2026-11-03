"""Legacy-compatible Hydra interaction for Hebe's native HF training operation."""

import importlib
import sys

from ._hydra_compat import bundled_recipe_aliases


def main_entry(config):
    """Submit the composed configuration unchanged to the Hebe training owner."""
    provider = importlib.import_module("alphahebe.integrations.verl.hf_training")
    if getattr(provider, "HF_TRAINING_API_VERSION", None) != 1:
        raise RuntimeError("HF training requires Hebe HF training API version 1.")
    operation = getattr(provider, "run_hf_training", None)
    if not callable(operation):
        raise RuntimeError("The Hebe installation does not expose run_hf_training.")
    return operation(config)


def main():
    """Preserve Hydra arguments, overrides and configuration introspection."""
    try:
        import hydra
    except ModuleNotFoundError as error:
        if error.name != "hydra":
            raise
        print(
            "alpha-hf-grpo: Install alphacore-cli[training] "
            "and a validated Hebe training environment.",
            file=sys.stderr,
        )
        return 2

    @hydra.main(
        config_path="pkg://alphahebe.integrations.verl.configs",
        config_name="hf_grpo",
        version_base=None,
    )
    def dispatch(config):
        return main_entry(config)

    with bundled_recipe_aliases({"ppo_trainer_hf": "hf_grpo"}):
        return dispatch()


if __name__ == "__main__":
    raise SystemExit(main())
