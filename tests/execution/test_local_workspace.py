"""Local workspaces preserve argv execution and caller-owned file boundaries."""

import sys
from pathlib import Path

import pytest

from alphacore.execution.local import LocalWorkspace


def test_execute_captures_exit_output_and_working_directory(tmp_path):
    workspace = LocalWorkspace(str(tmp_path))
    result = workspace.execute(
        [
            sys.executable,
            "-c",
            "import os,sys;print(os.getcwd());print('failure', file=sys.stderr);sys.exit(7)",
        ]
    )
    assert result.exit_code == 7
    assert Path(result.stdout.strip()) == tmp_path
    assert result.stderr == "failure\n"
    assert result.wall_time_sec >= 0
    workspace.upload("nested/input.bin", b"\x00\xff")
    assert workspace.download("nested/input.bin") == b"\x00\xff"
    workspace.close()
    assert tmp_path.is_dir(), "Caller-owned directories must survive cleanup"


def test_owned_directory_is_removed_and_argv_is_not_a_shell():
    workspace = LocalWorkspace(temp_prefix="core_test_")
    result = workspace.execute([sys.executable, "-c", "import sys;print(sys.argv[1])", "$(no);&|"])
    assert result.stdout == "$(no);&|\n"
    directory = workspace._workdir
    assert directory.name.startswith("core_test_")
    workspace.close()
    assert not directory.exists()
    workspace.close()


@pytest.mark.parametrize(
    "command", ["echo x;y", "echo x|y", "echo x&y", "echo\nx", "echo `x`", "echo $(x)"]
)
def test_string_commands_reject_shell_syntax(tmp_path, command):
    with pytest.raises(ValueError, match="Unsafe shell"):
        LocalWorkspace(str(tmp_path)).execute(command)


@pytest.mark.parametrize("relative", ["../outside", "/absolute"])
def test_file_operations_refuse_path_escape(tmp_path, relative):
    workspace = LocalWorkspace(str(tmp_path))
    for operation in (
        lambda: workspace.upload(relative, b"x"),
        lambda: workspace.download(relative),
    ):
        with pytest.raises(ValueError, match="Path traversal"):
            operation()


def test_file_operations_refuse_symlink_escape(tmp_path):
    workspace_dir = tmp_path / "workspace"
    outside = tmp_path / "outside"
    outside.mkdir()
    workspace = LocalWorkspace(str(workspace_dir))
    (workspace_dir / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="Path traversal"):
        workspace.upload("link/target", b"x")
    assert not (outside / "target").exists()
