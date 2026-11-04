"""Resolve versioned improvement operations with explicit legacy compatibility."""

from importlib import import_module

_SERVICE = "alphahebe.improvement_service.api"
_LEGACY = {
    "run_off_policy": (
        "alphahebe.integrations.verl.off_policy",
        "main_entry",
        "OFF_POLICY_TRAINING_API_VERSION",
    ),
    "run_hf_training": (
        "alphahebe.integrations.verl.hf_training",
        "run_hf_training",
        "HF_TRAINING_API_VERSION",
    ),
    "run_native_training": (
        "alphahebe.integrations.apollo.training",
        "run_native_training",
        "NATIVE_TRAINING_API_VERSION",
    ),
    "run_pretraining": (
        "alphahebe.integrations.megatron.main_pretrain",
        "main_entry",
        "PRETRAINING_API_VERSION",
    ),
    "prepare_reference_cache": (
        "alphahebe.integrations.verl.prepare_dpo_reference",
        "prepare_reference_cache",
        None,
    ),
    "get_checkpoint_converter": (
        "alphahebe.integrations.megatron.converters",
        "get_converter",
        None,
    ),
    "decoder_weights_parity": (
        "alphahebe.integrations.megatron.converters.parity_check",
        "decoder_weights_parity",
        None,
    ),
    "causal_mlp_logit_parity": (
        "alphahebe.integrations.megatron.converters.parity_check",
        "causal_mlp_logit_parity",
        None,
    ),
    "load_pipeline_config": ("alphahebe.pipeline.config", "load_pipeline_config", None),
    "run_pipeline": ("alphahebe.pipeline.runtime", "run_pipeline", None),
    "RunRepository": ("alphahebe.runs", "RunRepository", None),
    "RunHistory": ("alphahebe.runs.history", "RunHistory", None),
    "inspect_run": ("alphahebe.runs.operations", "inspect_run", None),
    "export_artifact": ("alphahebe.runs.operations", "export_artifact", None),
    "materialize_version": ("alphahebe.runs.restoration", "materialize_version", None),
    "restore_version": ("alphahebe.runs.restoration", "restore_version", None),
    "fork_version": ("alphahebe.runs.restoration", "fork_version", None),
    "optimize_diana_file": ("alphahebe.integrations.diana.optimize", "run_file", None),
    "replay_diana_execution": (
        "alphahebe.integrations.diana.replay",
        "replay_saved_execution",
        None,
    ),
    "DianaEvaluationEnvelope": (
        "alphahebe.integrations.diana.execution",
        "EvaluationEnvelope",
        None,
    ),
    "DianaModelEvaluator": (
        "alphahebe.integrations.diana.model_evaluation",
        "DianaModelEvaluator",
        None,
    ),
}
_LEGACY_RESOURCES = {
    "off_policy": "pkg://alphahebe.integrations.verl.configs",
    "hf": "pkg://alphahebe.integrations.verl.configs",
    "native": "pkg://alphahebe.integrations.apollo.on_policy.configs",
}


def _service():
    try:
        provider = import_module(_SERVICE)
    except ModuleNotFoundError as error:
        if error.name == _SERVICE or _SERVICE.startswith(str(error.name) + "."):
            return None
        raise
    if getattr(provider, "IMPROVEMENT_SERVICE_API_VERSION", None) != 1:
        raise RuntimeError("Improvement requires Hebe improvement service API version 1.")
    return provider


def operation(name: str):
    """Return the exact provider callable without wrapping its behavior.

    A broken or incompatible canonical provider never falls back. Only an
    absent service module selects the historical public entry and version gate.
    """
    module, attribute, version = _LEGACY[name]
    provider = _service()
    if provider is not None:
        attribute = name
    else:
        provider = import_module(module)
        if version is not None and getattr(provider, version, None) != 1:
            raise RuntimeError(f"Training requires compatible Hebe API version 1: {version}.")
    result = getattr(provider, attribute)
    if not callable(result):
        raise RuntimeError(f"The Hebe installation does not expose callable {name}.")
    return result


def training_config_resource(profile: str) -> str:
    """Query the provider-owned URI while preserving older recipe resources."""
    legacy = _LEGACY_RESOURCES[profile]
    provider = _service()
    return legacy if provider is None else provider.training_config_resource(profile)
