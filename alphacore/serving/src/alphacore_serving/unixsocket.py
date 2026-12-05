"""Validate filesystem Unix socket addresses before starting services."""

import os
import sys


def validate_socket_path(path):
    # sun_path includes its terminating NUL (104 bytes on Darwin, 108 on Linux).
    limit = 103 if sys.platform == "darwin" else 107
    encoded = os.fsencode(path)
    if not encoded or b"\0" in encoded or len(encoded) > limit:
        raise ValueError(
            f"Unix socket path uses {len(encoded)} bytes; maximum is {limit} on {sys.platform}. "
            "Choose a shorter private directory under /tmp for actions.socket or the gateway "
            "configuration (which also locates its handoff socket)."
        )
