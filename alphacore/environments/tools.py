"""Typed atomic-tool adaptation; application decoding and grants stay outside."""

from __future__ import annotations

from dataclasses import dataclass

from alphacore.execution.tools.base import (
    ExecutionContext,
    ToolError,
    ToolExecutor,
    ToolRequest,
    ToolResponse,
)
from alphacore.execution.tools.schemas import ToolCallRecord


@dataclass(frozen=True, slots=True)
class ToolInvocation:
    """A normalized call and its pre-execution error or retained attempt record."""

    request: ToolRequest
    outcome: ToolError | ToolResponse
    record: ToolCallRecord | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.request, ToolRequest):
            raise TypeError("request must be ToolRequest")
        if isinstance(self.outcome, ToolError):
            if self.record is not None:
                raise ValueError("pre-execution errors cannot have an attempt record")
            return
        if not isinstance(self.outcome, ToolResponse):
            raise TypeError("outcome must be ToolResponse or ToolError")
        if not isinstance(self.record, ToolCallRecord):
            raise TypeError("an attempted response requires ToolCallRecord")
        if (
            self.outcome.call_id != self.request.call_id
            or self.outcome.tool_id != self.request.tool_id
            or self.record.tool_id != self.outcome.tool_id
        ):
            raise ValueError("tool invocation identities must agree")


class ToolEnvironment:
    """Own an atomic executor, its optional preflight, audit adaptation and close.

    Callers supply already decoded, authorized requests and execution bounds.
    The executor remains responsible for enforcing the context's timeout/step
    limits. An optional call-count limit is enforced here before preflight or
    execution. It counts normalized invocations, including preflight refusals;
    model parsing errors and role-policy budgets belong to the application.
    No final-answer detection, observation formatting or grading lives here.
    """

    def __init__(self, executor: ToolExecutor, *, max_calls: int | None = None) -> None:
        if not isinstance(executor, ToolExecutor):
            raise TypeError("ToolEnvironment requires ToolExecutor")
        if max_calls is not None and (type(max_calls) is not int or max_calls < 1):
            raise ValueError("max_calls must be a positive integer when provided")
        self.executor = executor
        self._max_calls = max_calls
        self._calls = 0
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def invoke(self, request: ToolRequest, context: ExecutionContext) -> ToolInvocation:
        if self._closed:
            raise RuntimeError("ToolEnvironment is closed")
        if not isinstance(request, ToolRequest) or not isinstance(context, ExecutionContext):
            raise TypeError("invoke requires ToolRequest and ExecutionContext")
        if self._max_calls is not None and self._calls >= self._max_calls:
            return ToolInvocation(
                request,
                ToolError(
                    stage="policy",
                    code="tool_call_limit",
                    message="the supplied environment call limit is exhausted",
                    call_id=request.call_id,
                    tool_id=request.tool_id,
                ),
            )
        self._calls += 1
        preflight = getattr(self.executor, "preflight", None)
        if callable(preflight):
            error = preflight(request, context)
            if error is not None:
                if not isinstance(error, ToolError):
                    raise TypeError("executor preflight must return ToolError or None")
                return ToolInvocation(request, error)
        response = self.executor.execute(request, context)
        if not isinstance(response, ToolResponse):
            raise TypeError("ToolExecutor must return ToolResponse")
        if response.call_id != request.call_id or response.tool_id != request.tool_id:
            raise ValueError("ToolExecutor response identity must match its request")
        record = ToolCallRecord(
            tool_id=response.tool_id,
            args=request.arguments,
            stdout=response.stdout,
            stderr=response.stderr,
            exit_code=response.exit_code,
            artifacts=list(response.artifacts),
        )
        return ToolInvocation(request, response, record)

    def close(self) -> None:
        """Close once after success; a failed owned cleanup remains retryable."""
        if self._closed:
            return
        close = getattr(self.executor, "close", None)
        if callable(close):
            close()
        self._closed = True


__all__ = ["ToolEnvironment", "ToolInvocation"]
