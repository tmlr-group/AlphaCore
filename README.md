# AlphaCore

Shared execution mechanisms for AlphaApollo, AlphaDiana and AlphaHebe.
The foundation has no runtime dependencies and supports Python 3.10 and later.
It does not own datasets, evaluation criteria, optimization policy, training
objectives, or application workflows. Optional [CLI](apps/cli), [GUI](apps/gui)
and [terminal](apps/tui) applications use public backend operations independently
of the foundation package.

The independent [optional shared-serving package](packages/serving) provides an
experimental authenticated gateway and explicit replica admission/drain lifecycle.
It is not required for foundation imports or local Mac generation.

The [shared execution owner](docs/execution-concurrency.md) provides explicit
process-local resource admission, cancellation and physical settlement. It is
available without extras; generation and application consumers opt into its
resource bindings separately.

The opt-in [GenerationDispatcher](docs/generation-dispatch.md) connects shared
admission to OpenAI-compatible and verl transports through one sync/async/batch
facade, retaining unresolved remote work until physical settlement is confirmed.

The first extraction provides `alphacore.hashing.file_sha256(Path)`, preserving
the streaming checksum used by Apollo model verification and Diana artifacts.
`alphacore.identity.component_identity()` records the effective Core source and
resource hashes, import origin, version and available checkout revision. It is
provenance evidence, not release authorization or a substitute for file isolation.

`alphacore.identity.measure_package(module, distribution_name)` also checks that
the imported package belongs to the named distribution. For installed wheels it
validates the complete package inventory against RECORD, including missing,
changed and additional resources. Applications must still compare the measured
file hashes with an independently trusted manifest; self-consistent metadata
does not establish a trusted source revision. Editable origins and dirty Git
state are explicitly reported.

`alphacore.text` provides the existing shared marker scanners and lightweight
LaTeX wrapper removal. It does not select a benchmark extraction protocol, judge
correctness, remove units, or define voting policy.

`alphacore.process` (the optional `process` extra) owns private process records,
atomic persistence and exact PID/creation-time cleanup. Callers retain their
record schema and public exception class through explicit `schema` and
`error_type` arguments. Sandbox profiles, candidate attribution and resource
limits remain in their execution owners. The mechanism does not attest that a
platform sandbox prevents access; platform enforcement requires its own checks.

Podman callers can explicitly grant [slirp4netns host-loopback access](docs/refactor/podman-loopback-network.md)
through a validated sandbox profile. Default networking and isolation settings
remain unchanged; the application owns endpoint restrictions and live acceptance.

```sh
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m pytest -q
.venv/bin/ruff check src tests scripts
.venv/bin/ruff format --check src tests scripts
.venv/bin/python scripts/check_wheel.py
```

Run `python tests/performance/measure_storage.py /path/to/new-report.json` for
the internal storage performance fixture. The report includes warm-cache
samples and medians for hashing, bounded reads and atomic JSON writes.

Use a frozen wheel for cross-repository acceptance. Do not edit a shared Core
checkout while a consumer is under test. Record the actual four repository SHAs,
wheel hashes, environment and check outcomes in the compatibility record. A
successful foundation test is not evidence that an untested consumer migrated.

The coordinating scope is [Apollo issue #626](https://github.com/tmlr-group/AlphaApollo/issues/626).

The [shared development skills](SKILLS.md) preserve the seven workflow entry
names; each target repository retains its own policy and validation commands.
The [compatibility register](docs/development/compatibility.md) is the canonical
record of tested combinations and explicitly limited acceptance scopes.

Use the [package-combination tool](docs/package-combinations.md) to validate and
export a reviewed set of first-party wheels or run a full local installation
gate. Portable manifests live in `combinations/`; ordinary dependency profiles
and runtime trust approvals remain separate.
