"""Build a GUI wheel and verify standalone help in an unrelated directory."""

import os
import subprocess
import sys
import tempfile
import venv
from pathlib import Path
from zipfile import ZipFile

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="alphacore-gui-wheel-") as temporary:
    outside = Path(temporary)
    subprocess.run(
        [sys.executable, "-m", "build", "--wheel", "--outdir", str(outside / "dist")],
        cwd=root,
        check=True,
    )
    (wheel,) = (outside / "dist").glob("*.whl")
    # Incremental setuptools builds can retain obsolete hashed frontend chunks.
    prefix = "alphacore_gui/evaluation/web/"
    source = root / "src/alphacore_gui/evaluation/web"
    expected = {
        path.relative_to(source).as_posix(): path.read_bytes()
        for path in source.rglob("*")
        if path.is_file()
    }
    with ZipFile(wheel) as archive:
        actual = {
            name.removeprefix(prefix): archive.read(name)
            for name in archive.namelist()
            if name.startswith(prefix) and not name.endswith("/")
        }
    assert actual == expected, (
        "GUI wheel must contain exactly the current frontend assets; clean stale build output"
    )
    environment = outside / "environment"
    venv.create(environment, with_pip=True)
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run([str(python), "-m", "pip", "install", str(wheel)], cwd=outside, check=True)
    subprocess.run([str(python), "-m", "pip", "check"], cwd=outside, check=True)
    subprocess.run([str(python), "-I", "-m", "alphacore_gui", "--help"], cwd=outside, check=True)
    missing = subprocess.run(
        [str(python), "-I", "-m", "alphacore_gui"], cwd=outside, capture_output=True, text=True
    )
    assert missing.returncode == 2 and "compatible Apollo" in missing.stderr, missing
    subprocess.run(
        [
            str(python),
            "-I",
            "-c",
            """
from importlib.resources import files
from alphacore_gui.http import ASSETS
for name, mime in ASSETS.values():
    content = files('alphacore_gui').joinpath('web', name).read_bytes()
    assert content
    if mime == 'image/png':
        assert content.startswith(b'\\x89PNG\\r\\n\\x1a\\n')
""",
        ],
        cwd=outside,
        check=True,
    )
    print("GUI wheel: standalone help, assets, provider diagnostic, and pip check passed.")
