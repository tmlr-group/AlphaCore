"""Compose the existing Hydra recipe and invoke the public Hebe operation."""

import importlib
import sys


def main_entry(config):
    provider = importlib.import_module("alphahebe.integrations.verl.off_policy")
    if getattr(provider, "OFF_POLICY_TRAINING_API_VERSION", None) != 1:
        raise RuntimeError(
            "Training requires compatible Hebe API version 1: OFF_POLICY_TRAINING_API_VERSION."
        )
    return provider.main_entry(config)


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
        config_path="pkg://alphahebe.integrations.verl.configs",
        config_name="sft",
        version_base=None,
    )
    def dispatch(config):
        return main_entry(config)

    return dispatch()


if __name__ == "__main__":
    raise SystemExit(main())
