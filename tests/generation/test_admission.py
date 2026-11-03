"""Profile policy must be explicit; transport cancellation preserves evidence."""

from types import SimpleNamespace as NS

import pytest
from test_chat_stream import chunk, run

from alphacore.generation import OpenAICompatibleGenerationBackend


@pytest.mark.parametrize("policy", [None, NS(validate_transport=lambda *_: None)])
def test_profile_without_complete_policy_is_rejected_before_client_construction(policy):
    def forbidden(**_options):
        raise AssertionError("an incomplete policy must not construct a provider client")

    with pytest.raises(TypeError, match="explicit complete profile_policy"):
        OpenAICompatibleGenerationBackend(
            base_url="http://127.0.0.1:8080/v1",
            local_profile={"mode": "tools"},
            profile_policy=policy,
            client_factory=forbidden,
        )


def test_stop_closes_partial_stream_and_preserves_unknown_usage():
    class Stopped(RuntimeError):
        pass

    class Control:
        cancelled = False

        def check(self):
            if self.cancelled:
                raise Stopped("cancelled")

        def remaining_seconds(self):
            self.check()
            return None

    control, events = Control(), []

    def chunks():
        yield chunk("partial")
        control.cancelled = True
        yield chunk("never displayed", finish="stop")

    backend, request, stream = run(chunks(), events)
    backend._execution_control = control
    with pytest.raises(Stopped):
        backend.generate(request)
    assert stream.closed
    assert [event["text"] for event in events if event["kind"] == "text_delta"] == ["partial"]
    assert events[-1]["kind"] == "generation_failed"
    assert not any("usage" in event for event in events)
