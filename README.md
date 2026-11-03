# AlphaCore

Shared execution mechanisms for AlphaApollo, AlphaDiana and AlphaHebe.
The foundation has no runtime dependencies and supports Python 3.10 and later.
It does not own datasets, evaluation criteria, optimization policy, training
objectives, or application workflows. Interaction applications will be packaged
separately when their concrete provider contracts are migrated.

The first extraction provides `alphacore.hashing.file_sha256(Path)`, preserving
the streaming checksum used by Apollo model verification and Diana artifacts.
`alphacore.identity.component_identity()` records the effective Core source and
resource hashes, import origin, version and available checkout revision. It is
provenance evidence, not release authorization or a substitute for file isolation.

```sh
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m pytest -q
.venv/bin/ruff check src tests scripts
.venv/bin/ruff format --check src tests scripts
.venv/bin/python scripts/check_wheel.py
```

Use a frozen wheel for cross-repository acceptance. Do not edit a shared Core
checkout while a consumer is under test. Record the actual four repository SHAs,
wheel hashes, environment and check outcomes in the compatibility record. A
successful foundation test is not evidence that an untested consumer migrated.

The coordinating scope is [Apollo issue #626](https://github.com/tmlr-group/AlphaApollo/issues/626).
