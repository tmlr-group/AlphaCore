"""Compose the existing Hydra recipe and invoke the public Hebe operation."""

import importlib
import sys

from ._hydra_compat import bundled_recipe_aliases


def main_entry(config):
    provider = importlib.import_module("alphahebe.integrations.apollo.training")
    if getattr(provider, "NATIVE_TRAINING_API_VERSION", None) != 1:
        raise RuntimeError(
            "Training requires compatible Hebe API version 1: NATIVE_TRAINING_API_VERSION."
        )
    return provider.run_native_training(config)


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
        config_path="pkg://alphahebe.integrations.apollo.on_policy.configs",
        config_name="ppo_trainer_sokoban",
        version_base=None,
    )
    def dispatch(config):
        return main_entry(config)

    with bundled_recipe_aliases({"alphaapollo_on_policy": "native_on_policy"}):
        return dispatch()


if __name__ == "__main__":
    raise SystemExit(main())
