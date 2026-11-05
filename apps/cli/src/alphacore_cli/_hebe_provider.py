"""Resolve operations exclusively through the versioned improvement service."""

from importlib import import_module

_SERVICE = "alphahebe.improvement_service.api"


def _service():
    provider = import_module(_SERVICE)
    if getattr(provider, "IMPROVEMENT_SERVICE_API_VERSION", None) != 1:
        raise RuntimeError("Improvement requires Hebe improvement service API version 1.")
    return provider


def operation(name: str):
    """Return the canonical provider callable without wrapping its behavior."""
    result = getattr(_service(), name)
    if not callable(result):
        raise RuntimeError(f"The Hebe installation does not expose callable {name}.")
    return result


def training_config_resource(profile: str) -> str:
    """Query the provider-owned configuration URI without loading a trainer."""
    return _service().training_config_resource(profile)
