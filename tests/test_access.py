"""Real identity and workspace boundaries, using local expiring credentials."""

import time

import pytest

from alphacore.access import AccessDenied, AccessStore


@pytest.fixture
def identities(tmp_path):
    store = AccessStore(tmp_path / "identity")
    store.register_workspace("alpha", "Alpha", tmp_path / "alpha")
    store.register_workspace("bravo", "Bravo", tmp_path / "bravo")
    store.bootstrap("admin", "correct-admin-password", ["alpha", "bravo"])
    token = store.login("admin", "correct-admin-password")["token"]
    return store, token, store.authenticate(token, "alpha")


@pytest.mark.parametrize(
    "role,allowed,denied",
    [
        ("viewer", "read", "review"),
        ("reviewer", "review", "edit"),
        ("editor", "trial", "manage"),
        ("admin", "manage", None),
    ],
)
def test_roles_do_not_cross_workspaces(identities, role, allowed, denied):
    store, _, admin = identities
    invitation = store.invite(admin, username=f"test-{role}", role=role)
    store.accept_invitation(invitation["token"], "correct-user-password")
    token = store.login(f"test-{role}", "correct-user-password")["token"]
    actor = store.authenticate(token, "alpha")
    actor.require(allowed)
    if denied:
        with pytest.raises(AccessDenied):
            actor.require(denied)
    with pytest.raises(AccessDenied):
        store.authenticate(token, "bravo")
    assert [w["id"] for w in store.workspaces(token)] == ["alpha"]


def test_invitation_is_single_use_and_cannot_reset_existing_account(identities):
    store, _, admin = identities
    invitation = store.invite(admin, username="reviewer", role="reviewer")
    store.accept_invitation(invitation["token"], "correct-user-password")
    with pytest.raises(AccessDenied):
        store.accept_invitation(invitation["token"], "different-password")
    another = store.invite(admin, username="reviewer", role="editor")
    with pytest.raises(AccessDenied):
        store.accept_invitation(another["token"], "different-password")


def test_scoped_key_revocation_and_session_expiry_preserve_identity(identities, monkeypatch):
    store, token, admin = identities
    key = store.create_key(admin, scopes=["read"], ttl=60)
    actor = store.authenticate(key["token"], "alpha")
    assert actor.subject == admin.subject
    with pytest.raises(AccessDenied):
        actor.require("edit")
    with pytest.raises(AccessDenied):
        store.authenticate(key["token"], "bravo")
    store.revoke(admin, credential_id=key["credential_id"])
    with pytest.raises(AccessDenied):
        store.authenticate(key["token"], "alpha")
    future = time.time() + 86401
    monkeypatch.setattr(time, "time", lambda: future)
    with pytest.raises(AccessDenied):
        store.authenticate(token, "alpha")
    assert actor.subject == admin.subject


def test_last_admin_and_duplicate_bootstrap_are_protected(identities):
    store, _, admin = identities
    with pytest.raises(AccessDenied):
        store.set_role(admin, subject=admin.subject, role="viewer")
    with pytest.raises(AccessDenied):
        store.bootstrap("second", "correct-admin-password", ["alpha"])


def test_secrets_never_appear_in_database_or_member_listing(identities):
    store, token, admin = identities
    key = store.create_key(admin, scopes=["read"])
    data = store.path.read_bytes()
    for sentinel in (token, key["token"], "correct-admin-password"):
        assert sentinel.encode() not in data
    assert "password" not in str(store.members(admin))


def test_role_change_takes_effect_for_existing_credentials(identities):
    store, _, admin = identities
    invitation = store.invite(admin, username="editor", role="editor")
    subject = store.accept_invitation(invitation["token"], "correct-user-password")["subject"]
    token = store.login("editor", "correct-user-password")["token"]
    store.authenticate(token, "alpha").require("edit")
    store.set_role(admin, subject=subject, role="viewer")
    with pytest.raises(AccessDenied):
        store.authenticate(token, "alpha").require("edit")


def test_background_refresh_rechecks_role_revocation_and_expiry(identities, monkeypatch):
    store, _, admin = identities
    invitation = store.invite(admin, username="background-editor", role="editor")
    subject = store.accept_invitation(invitation["token"], "correct-user-password")["subject"]
    token = store.login("background-editor", "correct-user-password")["token"]
    original = store.authenticate(token, "alpha")
    store.refresh(original).require("trial")
    store.set_role(admin, subject=subject, role="viewer")
    with pytest.raises(AccessDenied):
        store.refresh(original).require("trial")
    store.set_role(admin, subject=subject, role="editor")
    key = store.create_key(admin, scopes=["read", "trial"], ttl=60)
    scoped = store.authenticate(key["token"], "alpha")
    assert store.refresh(scoped).scopes == frozenset({"read", "trial"})
    store.revoke(admin, credential_id=key["credential_id"])
    with pytest.raises(AccessDenied):
        store.refresh(scoped)
    future = time.time() + 86401
    monkeypatch.setattr(time, "time", lambda: future)
    with pytest.raises(AccessDenied):
        store.refresh(original)
