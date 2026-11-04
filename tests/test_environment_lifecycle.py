"""Consumer-neutral lifecycle, legacy serialization and explicit failure boundaries."""

import math

import pytest

from alphacore.environments.lifecycle import (
    BaseEnvironment,
    Env,
    EnvironmentContext,
    EnvironmentInitResult,
    EnvironmentLifecycleError,
    EnvironmentSession,
    EnvironmentState,
    EnvironmentTransition,
    EnvStepOutput,
)
from alphacore.execution.tools.base import ExecutionContext


def test_context_copies_caller_payload_without_exposing_it_in_repr():
    payload = {"private_input": {"value": "protected"}}
    context = EnvironmentContext("session", "subject", task_payload=payload)
    payload["private_input"]["value"] = "changed"
    assert context.task_payload == {"private_input": {"value": "protected"}}
    assert "protected" not in repr(context)


def test_session_enforces_lifecycle_and_preserves_snapshot_values():
    session = EnvironmentSession("session", "subject", branch_id="branch")
    assert session.state is EnvironmentState.CREATED
    with pytest.raises(EnvironmentLifecycleError):
        session.advance()
    session.activate()
    with pytest.raises(EnvironmentLifecycleError):
        session.activate()
    assert session.execution_context(timeout_s=2) == ExecutionContext(
        session_id="session", actor="subject", branch_id="branch", timeout_s=2
    )
    session.advance()
    session.terminate("caller_selected")
    snapshot = session.snapshot()
    assert snapshot["state"] == "terminated"
    assert snapshot["termination_reason"] == "caller_selected"
    assert snapshot["step_index"] == 1
    with pytest.raises(EnvironmentLifecycleError):
        session.advance()
    session.close()
    ended = session.ended_at
    session.close()
    assert session.ended_at == ended
    assert session.snapshot()["state"] == "closed"


def test_failure_is_explicit_and_does_not_reactivate():
    session = EnvironmentSession("session", "subject")
    session.activate()
    session.fail("backend_failure")
    assert session.state is EnvironmentState.FAILED
    with pytest.raises(EnvironmentLifecycleError):
        session.terminate("finished")
    session.close()
    assert session.termination_reason == "backend_failure"


@pytest.mark.parametrize("reward", [True, "0", math.inf, -math.inf, math.nan])
def test_transition_rejects_invalid_rewards(reward):
    with pytest.raises((ValueError, TypeError)):
        EnvironmentTransition("observation", reward, False)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"done": True},
        {"done": False, "termination_reason": "finished"},
        {"done": False, "success": True},
    ],
)
def test_transition_refuses_inconsistent_terminal_state(kwargs):
    with pytest.raises(ValueError):
        EnvironmentTransition("observation", 0, **kwargs)


def test_transition_mapping_is_the_preserved_legacy_record():
    transition = EnvironmentTransition(
        "observation",
        0,
        True,
        success=False,
        termination_reason="max_steps",
        response_format_valid=False,
        metadata={"nested": {"value": 1}},
    )
    output = dict(transition)
    assert set(output) == EnvStepOutput.__required_keys__
    assert output["observations"] == "observation"
    assert output["reward"] == 0.0
    assert output["metadata"]["action_valid"] is False
    output["metadata"]["nested"]["value"] = 2
    assert transition.metadata["nested"]["value"] == 1


def test_independent_consumer_uses_the_contract_without_an_apollo_runtime():
    class EchoEnvironment(BaseEnvironment[str, str]):
        def __init__(self):
            self.closed = False

        def init(self, context):
            return EnvironmentInitResult(context.user_prompt, {"session": context.session_id})

        def step(self, action):
            return EnvironmentTransition(action, 0, True, termination_reason="caller_finished")

        def close(self):
            self.closed = True

    environment = EchoEnvironment()
    with environment as active:
        observation, metadata = active.init(
            EnvironmentContext("session", "external_consumer", user_prompt="input")
        )
        assert (observation, metadata) == ("input", {"session": "session"})
        assert active.step("answer").termination_reason == "caller_finished"
    assert environment.closed
    assert not hasattr(Env, "reset")
