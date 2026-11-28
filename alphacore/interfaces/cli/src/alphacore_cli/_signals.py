# Copyright 2026 TMLR Group
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""SIGTERM handling shared by the long-running Apollo commands."""

from __future__ import annotations

import signal
import threading
from collections.abc import Callable


class Terminated(KeyboardInterrupt):
    """SIGTERM delivered to a running command."""


def interrupt_on_sigterm(interrupt_agents: Callable[[], None] | None = None):
    """Unwind a running command on SIGTERM as on Ctrl-C; return the prior handler.

    Python's default SIGTERM action exits without unwinding, so agents, workspace
    containers and simulator workers outlived a terminated command. Raising here
    runs their existing cleanup. Later SIGTERMs are ignored so they cannot abort
    that cleanup halfway; the caller restores the returned handler afterwards.

    ``interrupt_agents`` (a provider hook) stops work on other threads, which
    this main-thread exception cannot reach. It runs inside the signal handler,
    so it must be async-signal-safe: no locks, no blocking.
    Signal handlers can be installed only from the main thread.
    """

    if threading.current_thread() is not threading.main_thread():
        return None

    def terminate(signum, frame):  # noqa: ARG001 - signal handler signature
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        try:
            if interrupt_agents is not None:
                interrupt_agents()
        finally:
            # A failing hook must not turn termination into an ordinary error;
            # its exception stays attached as the context of Terminated.
            raise Terminated

    return signal.signal(signal.SIGTERM, terminate)
