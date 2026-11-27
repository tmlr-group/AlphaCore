"""Translate historical bundled recipe names without changing custom recipes."""

import sys
from contextlib import contextmanager


def recipe_arguments(arguments, aliases):
    """Keep explicit search paths and all ordinary Hydra overrides untouched."""
    path_flags = ("--config-path", "-cp", "--config-dir", "-cd")
    if any(arg.split("=", 1)[0] in path_flags for arg in arguments):
        return list(arguments)
    translated = list(arguments)

    def renamed(name):
        suffix = ".yaml" if name.endswith(".yaml") else ""
        stem = name[:-5] if suffix else name
        return aliases.get(stem, stem) + suffix

    for index, argument in enumerate(arguments):
        flag, separator, value = argument.partition("=")
        if flag not in {"--config-name", "-cn"}:
            continue
        if separator:
            translated[index] = flag + "=" + renamed(value)
        elif index + 1 < len(arguments):
            translated[index + 1] = renamed(arguments[index + 1])
    return translated


@contextmanager
def bundled_recipe_aliases(aliases):
    """Expose aliases only while Hydra parses this synchronous command."""
    original = sys.argv
    sys.argv = [original[0], *recipe_arguments(original[1:], aliases)]
    try:
        yield
    finally:
        sys.argv = original
