"""Explicit OpenPI transport boundaries without application pins or numerical runtimes."""

import socket
import time

import pytest

from alphacore.generation.vla.openpi import BoundedOpenPIClient


@pytest.fixture
def port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(4)
        yield listener.getsockname()[1]


class Connection:
    instances = []
    delay = 0
    inference_delay = 0

    def __init__(self, **kwargs):
        self.closed = 0
        self.calls = []
        self.endpoint = "ws://caller"
        self.options = kwargs
        time.sleep(type(self).delay)
        type(self).instances.append(self)

    def get_server_metadata(self):
        return {"source": "explicit-fixture", "extra": "preserved"}

    def infer(self, value):
        self.calls.append(value)
        time.sleep(type(self).inference_delay)
        return {"actions": [[1, 2]], "receipt": "unmodified"}

    def close(self):
        self.closed += 1


@pytest.fixture(autouse=True)
def reset_connection():
    Connection.instances = []
    Connection.delay = Connection.inference_delay = 0


def options(port):
    return dict(
        host="127.0.0.1",
        port=port,
        expected={"source": "explicit-fixture"},
        startup_timeout_s=0.5,
        infer_timeout_s=0.5,
        validate_expected=dict,
        validate_metadata=lambda frame, expected: dict(frame),
        client_identity="test.Connection",
        client_factory=Connection,
    )


@pytest.mark.parametrize("missing", ["validate_expected", "validate_metadata", "client_identity"])
def test_identity_policy_must_be_explicit_before_connection(port, missing):
    values = options(port)
    del values[missing]
    with pytest.raises(TypeError):
        BoundedOpenPIClient(**values)
    assert Connection.instances == []


@pytest.mark.parametrize("field", ["validate_expected", "validate_metadata", "client_factory"])
def test_invalid_callbacks_fail_closed(port, field):
    values = {**options(port), field: None}
    with pytest.raises(TypeError, match="callable"):
        BoundedOpenPIClient(**values)
    assert Connection.instances == []


def test_actual_transport_preserves_raw_output_and_reported_identity(port):
    client = BoundedOpenPIClient(**options(port))
    try:
        assert client.infer({"observation": [3]}) == {"actions": [[1, 2]], "receipt": "unmodified"}
        assert client.provenance["server_reported"] == {
            "source": "explicit-fixture",
            "extra": "preserved",
        }
        assert client.provenance["client"] == "test.Connection"
        assert Connection.instances[0].calls == [{"observation": [3]}]
    finally:
        client.close()
        client.close()
    assert Connection.instances[0].closed == 1


def test_rejected_metadata_closes_owned_connection(port):
    def reject(frame, expected):
        raise ValueError("wrong caller identity")

    with pytest.raises(ValueError, match="wrong caller identity"):
        BoundedOpenPIClient(**{**options(port), "validate_metadata": reject})
    assert Connection.instances[0].closed == 1


def test_abandoned_handshake_closes_late_connection(port):
    Connection.delay = 0.08
    with pytest.raises(TimeoutError, match="abandoned"):
        BoundedOpenPIClient(**{**options(port), "startup_timeout_s": 0.02})
    time.sleep(0.1)
    assert len(Connection.instances) == 1
    assert Connection.instances[0].closed == 1


def test_inference_timeout_closes_and_never_retries(port):
    client = BoundedOpenPIClient(**{**options(port), "infer_timeout_s": 0.01})
    Connection.inference_delay = 0.04
    with pytest.raises(TimeoutError, match="no retry"):
        client.infer({"observation": 3})
    with pytest.raises(RuntimeError, match="closed"):
        client.infer({"observation": 4})
    assert len(Connection.instances[0].calls) == 1
    assert Connection.instances[0].closed == 1
    time.sleep(0.05)


@pytest.mark.parametrize("value", [None, [], "identity"])
def test_expected_validator_invalid_return_rejects_before_acquisition(port, value):
    with pytest.raises(TypeError, match="validate_expected must return a mapping"):
        BoundedOpenPIClient(**{**options(port), "validate_expected": lambda _: value})
    assert Connection.instances == []


@pytest.mark.parametrize("value", [None, [], "identity"])
def test_metadata_validator_invalid_return_releases_acquisition(port, value):
    with pytest.raises(TypeError, match="validate_metadata must return a mapping"):
        BoundedOpenPIClient(
            **{**options(port), "validate_metadata": lambda frame, expected: value}
        )
    assert len(Connection.instances) == 1
    assert Connection.instances[0].closed == 1


def test_validator_results_are_snapshots(port):
    expected = {"source": "explicit-fixture"}
    metadata = {"source": "explicit-fixture", "extra": "preserved"}
    client = BoundedOpenPIClient(
        **{
            **options(port),
            "validate_expected": lambda _: expected,
            "validate_metadata": lambda frame, identity: metadata,
        }
    )
    try:
        expected["source"] = metadata["source"] = "changed-after-validation"
        assert client.provenance["expected"]["source"] == "explicit-fixture"
        assert client.provenance["server_reported"]["source"] == "explicit-fixture"
    finally:
        client.close()
