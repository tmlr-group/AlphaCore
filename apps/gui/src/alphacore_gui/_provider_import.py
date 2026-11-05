"""Load a relocated public API while retaining historical installed providers."""

from importlib import import_module


def load_relocated(module: str, legacy: str):
    try:
        return import_module(module)
    except ModuleNotFoundError as error:
        # Only an absent canonical path admits the historical provider. A broken
        # dependency inside an installed provider must remain visible.
        if error.name != module and not module.startswith(str(error.name) + "."):
            raise
        return import_module(legacy)
