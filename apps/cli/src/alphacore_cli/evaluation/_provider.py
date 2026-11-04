"""Load optional, versioned evaluation providers only after parsing arguments."""

from importlib import import_module


class ProviderUnavailable(RuntimeError):
    """The selected evaluation operation needs a compatible backend."""


def import_relocated(module: str, legacy: str):
    """Fall back only when the requested canonical module is absent."""
    try:
        return import_module(module)
    except ModuleNotFoundError as error:
        if error.name != module and not module.startswith(str(error.name) + "."):
            raise
        return import_module(legacy)


def require_diana(module: str, version_attribute: str, *, legacy: str | None = None):
    try:
        provider = import_relocated(module, legacy) if legacy else import_module(module)
    except ModuleNotFoundError as error:
        if (
            error.name == "alphadiana"
            or module.startswith(str(error.name) + ".")
            or error.name == module
        ):
            raise ProviderUnavailable(
                "Evaluation requires a compatible AlphaDiana installation. "
                "Install the Diana wheel from your validated system combination."
            ) from error
        raise ProviderUnavailable(
            f"The Diana installation is missing its dependency {error.name!r}."
        ) from error
    if getattr(provider, version_attribute, None) != 1:
        raise ProviderUnavailable(f"Evaluation requires {module} API version 1.")
    return provider


def parsed_provider(parser, module: str, version_attribute: str, *, legacy: str | None = None):
    try:
        return require_diana(module, version_attribute, legacy=legacy)
    except ProviderUnavailable as error:
        parser.error(str(error))
