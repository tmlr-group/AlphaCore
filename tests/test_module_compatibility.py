"""Keep existing consumer imports and module patches working after relocation."""

import subprocess
import sys
from importlib import import_module

import pytest

MODULES = [
    ("execution.tools.builtins._shell.bash", "execution.tools.builtins.bash"),
    ("access", "security.accounts_and_permissions"),
    ("identity", "security.package_verification"),
    ("immutable", "readonly_mapping"),
    ("json_codec", "stable_json"),
    ("media", "model_content.content_limits"),
    ("text", "model_content.answer_extraction"),
    ("workspace", "workspace_client.http_client"),
    ("workspace_mcp", "workspace_client.mcp_server"),
    ("containers", "execution.container_runtime.docker_program"),
    ("process", "execution.process_records"),
    ("hashing", "storage.hashing"),
    ("sqlite_snapshot", "storage.sqlite_snapshot"),
    ("callouts", "http_targets.event_delivery"),
    ("objectstores", "http_targets.object_store"),
    ("execution.local", "execution.working_directories.local_directory"),
    ("execution.workspace", "execution.working_directories"),
    ("execution.workspace.lease", "execution.working_directories.lease"),
    ("execution.workspace.snapshot", "execution.working_directories.snapshot"),
    ("execution.artifacts", "execution.artifact_writer"),
    ("generation.admission", "generation.profile_policy"),
    ("generation.connections", "generation.provider_grants"),
    ("generation.vla.openpi", "generation.vla.openpi_client"),
    ("environments.tools", "environments.tool_environment"),
    ("memory.backends", "memory.backend_registry"),
    ("memory.persistent", "memory.mem0_adapter"),
    ("memory.grep_stm", "memory.lexical_search"),
]

# Observation encoding has an explicit legacy-default adapter. Its output and
# import-order contract are checked separately from identical-module aliases.


@pytest.mark.parametrize("old,new", MODULES)
@pytest.mark.parametrize("reverse", [False, True])
def test_old_and_new_imports_share_module_state(old, new, reverse):
    # Separate processes exercise both import orders before either path is cached.
    names = ["alphacore." + old, "alphacore." + new]
    if reverse:
        names.reverse()
    code = """
import importlib
import sys
first, second = [importlib.import_module(name) for name in sys.argv[1:]]
assert first is second
first._consumer_patch = object()
assert second._consumer_patch is first._consumer_patch
"""
    subprocess.run([sys.executable, "-I", "-c", code, *names], check=True)


def test_storage_package_preserves_public_file_api():
    public = import_module("alphacore.storage")
    files = import_module("alphacore.storage.files")
    for name in public.__all__:
        assert getattr(public, name) is getattr(files, name)


def test_workspace_aliases_export_canonical_types():
    workspace = import_module("alphacore.execution.workspace")
    lease = import_module("alphacore.execution.working_directories.lease")
    snapshot = import_module("alphacore.execution.workspace.snapshot")
    assert workspace.WorkspaceLease is lease.WorkspaceLease
    assert workspace.WorkspaceSnapshotter is snapshot.WorkspaceSnapshotter
