"""Atomic tool adaptation without model decoding or application dependencies."""

import subprocess
import sys

import pytest

from alphacore.environments.tools import ToolEnvironment
from alphacore.execution.tools.base import ExecutionContext, ToolError, ToolRequest, ToolResponse


class SumProcess:
    def __init__(self):
        self.calls = 0
        self.closes = 0

    def execute(self, request, context):
        self.calls += 1
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                "import sys; print(sum(map(int, sys.argv[1:])))",
                "2",
                "3",
            ],
            capture_output=True,
            text=True,
            timeout=context.effective_timeout_s(2),
            check=False,
        )
        return ToolResponse(
            request.call_id, request.tool_id, result.stdout, result.stderr, result.returncode
        )

    def close(self):
        self.closes += 1


def test_independent_consumer_executes_once_and_retains_the_actual_attempt():
    executor = SumProcess()
    environment = ToolEnvironment(executor, max_calls=1)
    request = ToolRequest("call", "sum")
    context = ExecutionContext("session", timeout_s=1)
    result = environment.invoke(request, context)
    assert result.outcome.stdout == "5\n"
    assert result.record.stdout == "5\n"
    assert result.record.exit_code == 0
    refused = environment.invoke(ToolRequest("other", "sum"), context)
    assert isinstance(refused.outcome, ToolError)
    assert refused.outcome.code == "tool_call_limit"
    assert refused.record is None
    assert executor.calls == 1
    environment.close()
    environment.close()
    assert executor.closes == 1
    with pytest.raises(RuntimeError, match="closed"):
        environment.invoke(request, context)


def test_preflight_refusal_does_not_execute_or_fabricate_an_attempt():
    class Denied(SumProcess):
        def preflight(self, request, context):
            return ToolError("policy", "denied", "caller policy refused")

    executor = Denied()
    environment = ToolEnvironment(executor, max_calls=1)
    first = environment.invoke(ToolRequest("call", "sum"), ExecutionContext("session"))
    assert first.outcome.code == "denied"
    assert first.record is None
    second = environment.invoke(ToolRequest("call2", "sum"), ExecutionContext("session"))
    assert second.outcome.code == "tool_call_limit"
    assert executor.calls == 0


@pytest.mark.parametrize("value", [True, 0, -1, 1.5])
def test_invalid_call_limit_is_refused(value):
    with pytest.raises(ValueError):
        ToolEnvironment(SumProcess(), max_calls=value)


def test_response_identity_cannot_be_relabelled():
    class WrongIdentity(SumProcess):
        def execute(self, request, context):
            return ToolResponse("another-call", request.tool_id)

    environment = ToolEnvironment(WrongIdentity())
    with pytest.raises(ValueError, match="identity"):
        environment.invoke(ToolRequest("call", "sum"), ExecutionContext("session"))


def test_cleanup_failure_remains_retryable():
    class RetryClose(SumProcess):
        def close(self):
            self.closes += 1
            if self.closes == 1:
                raise OSError("owned cleanup failed")

    executor = RetryClose()
    environment = ToolEnvironment(executor)
    with pytest.raises(OSError):
        environment.close()
    assert not environment.closed
    environment.close()
    environment.close()
    assert environment.closed and executor.closes == 2


def test_invalid_preflight_result_does_not_execute():
    class InvalidPreflight(SumProcess):
        def preflight(self, request, context):
            return "pretend refusal"

    executor = InvalidPreflight()
    with pytest.raises(TypeError, match="preflight"):
        ToolEnvironment(executor).invoke(ToolRequest("call", "sum"), ExecutionContext("session"))
    assert executor.calls == 0
