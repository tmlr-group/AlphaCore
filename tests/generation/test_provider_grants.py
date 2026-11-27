"""Workspace provider grants bind a credential to an admitted endpoint/model."""

import pytest

from alphacore.access import AccessDenied
from alphacore.generation.connections import ProviderGrants


def profile():
    return {
        "name": "Fixture",
        "base_url": "http://127.0.0.1:9999/v1",
        "model": "fixture",
        "credential_ref": "FIXTURE_KEY",
        "allowed_models": ["fixture"],
        "capabilities": {"stream": True, "tools": False, "structured_output": False},
    }


@pytest.mark.parametrize(
    "change",
    [
        {"base_url": "https://ungranted.example/v1"},
        {"credential_ref": "OTHER_WORKSPACE_KEY"},
        {"model": "other", "allowed_models": ["other"]},
        {"capabilities": {"stream": True, "tools": True, "structured_output": False}},
    ],
)
def test_grant_rejects_credential_exfiltration_and_capability_escalation(change):
    policy = ProviderGrants([profile()])
    with pytest.raises(AccessDenied):
        policy.require_connection({**profile(), **change})


def test_profile_is_copied_and_an_empty_grant_denies_all():
    content = profile()
    policy = ProviderGrants([content])
    content["base_url"] = "https://mutated.example/v1"
    policy.require_connection(profile())
    public = policy.public_profiles()
    public[0]["allowed_models"].append("other")
    assert policy.public_profiles()[0]["allowed_models"] == ["fixture"]
    assert not policy.allows_credential("OTHER_KEY")
    with pytest.raises(AccessDenied):
        ProviderGrants([]).require_connection(profile())
