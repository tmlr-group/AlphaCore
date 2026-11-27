"""Compose the existing Hydra recipe and invoke the public Hebe operation."""

import sys

from ._hebe_provider import operation, training_config_resource
from ._hydra_compat import bundled_recipe_aliases


def main_entry(config):
    """Submit the composed configuration unchanged to the Hebe owner."""
    return operation("run_off_policy")(config)


def main():
    try:
        import hydra
    except ModuleNotFoundError as error:
        if error.name != "hydra":
            raise
        print(
            "Install alphacore-cli[training] and a validated Hebe training environment.",
            file=sys.stderr,
        )
        return 2

    @hydra.main(
        config_path=training_config_resource("off_policy"),
        config_name="sft",
        version_base=None,
    )
    def dispatch(config):
        return main_entry(config)

    with bundled_recipe_aliases(
        {"sft_trainer_informal_math": "sft", "dpo_trainer_informal_math": "dpo"}
    ):
        return dispatch()


if __name__ == "__main__":
    raise SystemExit(main())
