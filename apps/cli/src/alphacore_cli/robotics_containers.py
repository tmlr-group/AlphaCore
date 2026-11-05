"""Build declared robotics images or execute an explicit container command."""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Sequence
from types import ModuleType

from ._serving import provider

MODULE = "alphaapollo.domains.robotics.runtime.containers"
LEGACY_MODULE = "alphaapollo.common.execution.robotics.containers"


def main(argv: Sequence[str] | None = None, *, operation: ModuleType | None = None) -> int:
    """Parse arguments and call the installed or explicitly supplied API facade."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "exec"))
    parser.add_argument(
        "--env", required=True, help="Environment identifier from the Apollo catalog"
    )
    parser.add_argument("--engine", choices=("podman", "docker"), default="podman")
    parser.add_argument("--root", required=True)
    parser.add_argument("--gpu")
    parser.add_argument("--network", choices=("host",), help="Reach host-loopback model services")
    parser.add_argument("--runtime", help="Explicit OCI runtime for legacy Podman GPU integration")
    parser.add_argument("--base-image", help="Explicit harness base image for builds")
    parser.add_argument(
        "--mirror", help="Podman build-only bare Git mirrors under ROOT/builds/mirrors"
    )
    parser.add_argument("--assets", help="RoboCasa/LIBERO-Pro Podman build-only asset snapshot")
    values = list(sys.argv[1:] if argv is None else argv)
    separator = values.index("--") if "--" in values else len(values)
    args = parser.parse_args(values[:separator])
    args.remainder = tuple(values[separator + 1 :])
    if operation is None:
        operation = provider(parser, MODULE, legacy=LEGACY_MODULE)
    elif getattr(operation, "SERVING_API_VERSION", None) != 1:
        parser.error(f"{MODULE} requires serving API version 1")
    try:
        request = operation.ContainerInvocation(**vars(args))
        operation.validate_invocation(request)
    except ValueError as error:
        parser.error(str(error))
    try:
        return operation.execute_invocation(request)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"containers: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
