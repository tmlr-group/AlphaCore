"""Legacy-compatible Hydra interaction for Hebe's native HF training operation."""

import sys

from ._hebe_provider import operation, training_config_resource
from ._hydra_compat import bundled_recipe_aliases


def main_entry(config):
    """Submit the composed configuration unchanged to the Hebe owner."""
    return operation("run_hf_training")(config)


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
        config_path=training_config_resource("hf"),
        config_name="hf_grpo",
        version_base=None,
    )
    def dispatch(config):
        return main_entry(config)

    with bundled_recipe_aliases({"ppo_trainer_hf": "hf_grpo"}):
        return dispatch()


if __name__ == "__main__":
    raise SystemExit(main())
