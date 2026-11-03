"""Build and import the foundation wheel from outside the source checkout."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="alphacore-wheel-") as temporary:
    outside = Path(temporary)
    subprocess.run(
        [sys.executable, "-m", "build", "--wheel", "--outdir", str(outside / "dist")],
        cwd=root,
        check=True,
    )
    (wheel,) = (outside / "dist").glob("*.whl")
    environment = outside / "environment"
    venv.create(environment, with_pip=True)
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run([str(python), "-m", "pip", "install", str(wheel)], cwd=outside, check=True)
    subprocess.run([str(python), "-m", "pip", "check"], cwd=outside, check=True)
    code = """
import importlib.metadata
import json
from pathlib import Path
import alphacore
from alphacore.hashing import file_sha256
from alphacore.identity import component_identity, measure_package
artifact = Path('artifact')
artifact.write_bytes(b'abc')
assert file_sha256(artifact) == 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'
assert all('extra ==' in value for value in importlib.metadata.requires('alphacore') or [])
identity = component_identity()
assert identity['revision'] is None
assert identity['dirty'] is None
assert 'py.typed' in identity['files']
assert 'site-packages' in identity['package_origin']
measured = measure_package(alphacore, 'alphacore')
assert measured['record_verified'] is True
assert measured['package_sha256'] == identity['package_sha256']
print(json.dumps(identity, indent=2))
"""
    subprocess.run([str(python), "-I", "-c", code], cwd=outside, check=True)
    print(
        json.dumps({"wheel": wheel.name, "sha256": hashlib.sha256(wheel.read_bytes()).hexdigest()})
    )
