"""Workspace lease release is explicit, idempotent and retryable after failure."""

import pytest

from alphacore.execution.workspace import WorkspaceLease


def test_lease_releases_once():
    released = []
    lease = WorkspaceLease("owned-workspace", lambda: released.append(True))
    assert lease.ref == "owned-workspace" and not lease.released
    lease.close()
    lease.close()
    assert lease.released and released == [True]


def test_release_failure_retains_ownership_for_retry():
    calls = []

    def release():
        calls.append(True)
        if len(calls) == 1:
            raise OSError("still owned")

    lease = WorkspaceLease("owned-workspace", release)
    with pytest.raises(OSError, match="still owned"):
        lease.close()
    assert not lease.released
    lease.close()
    assert lease.released and len(calls) == 2


@pytest.mark.parametrize("ref", [None, "", " "])
def test_invalid_lease_identity_is_rejected(ref):
    with pytest.raises(ValueError, match="non-empty"):
        WorkspaceLease(ref, lambda: None)
