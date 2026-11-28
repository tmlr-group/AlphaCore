# AlphaCore installation and quick start

The foundation, CLI, browser, terminal and optional serving gateway are independent
distributions. Choose a row by the operation you plan to run. The two smoke paths
below were exercised in fresh Python 3.13 environments on macOS arm64.

## Choose an installation

| Goal | Packages and extras | Additional inputs | First check |
| --- | --- | --- | --- |
| Work on a foundation mechanism | `alphacore` from the Core checkout. Add `[dev]` when running the foundation test and lint tools. | Python 3.10+ with venv support and uv. Package builds resolve their ordinary build dependencies. | [Hash a known input](#run-the-foundation-smoke). |
| Inspect or develop the CLI | `alphacore-cli`. Base command help loads no backend. | For the wheel route, the reviewed Core CLI artifact in a verified wheel set. | [Read the installed command help](#run-the-cli-smoke). |
| Run Apollo tasks or workflows | `alphacore,alphacore-cli,alphaapollo` with `alphaapollo[cli,api]` for a live OpenAI-compatible endpoint. | Use Apollo's workflow and model profile. | Apollo installation and Quickstart. |
| Score or optimize through Core CLI | Diana evaluation uses `alphacore,alphacore-cli,alphadiana` and `alphadiana[cli]`. Hebe workflows use `alphacore,alphacore-cli,alphahebe` and `alphahebe[cli]`. | A real workload adds its model, data, method and execution prerequisites. | Quickstart in the matching Diana or Hebe checkout. |
| Open a browser workspace | Apollo Run uses `alphacore,alphacore-gui,alphaapollo` and `alphaapollo[web]`. Diana Evaluate uses `alphacore,alphacore-gui,alphadiana` and `alphadiana[dashboard,analysis]`. | Apollo needs a project/profile registry and state path. Diana needs config and result paths. Add a compatible Hebe provider explicitly for Improve. | [Browser launchers and service URLs](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/alphacore/interfaces/gui/README.md). |
| Open the terminal workbench | Standalone `alphacore-tui` wheel. | A local Apollo or Diana service URL for live operations, or an exported Hebe history file for readback. | [TUI keys, launch arguments and history](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/alphacore/interfaces/tui/README.md). |
| Serve shared inference | Standalone `alphacore-serving` wheel and its declared HTTP/process dependencies. | Authenticated gateway configuration, an admitted model engine and an owned controller. | [Admission, draining and restart checks](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/alphacore/serving/README.md). |

Core, CLI, GUI and the three backend wheels are covered by the six-distribution
manifest format. TUI and serving have their own installation instructions. The
[compatibility register](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/development/compatibility.md) records the measured
platforms, revisions and workload limits of specific wheel combinations.

## Run the foundation smoke

From the Core checkout with `python3` and `uv` on `PATH`, create a fresh
environment. uv resolves the package and build requirements from an available
index or a populated cache.

<!-- quickstart-check: core-foundation -->
```sh
quick_root="$(mktemp -d)"
python3 -m venv "$quick_root/env"
. "$quick_root/env/bin/activate"
uv pip install --python "$VIRTUAL_ENV/bin/python" -e .
python -m pip check
mkdir "$quick_root/run"

python -I - "$quick_root/run" <<'PY'
from pathlib import Path
import sys

from alphacore.storage.hashing import file_sha256

output = Path(sys.argv[1])
fixture = output / "input.bin"
fixture.write_bytes(b"abc")
digest = file_sha256(fixture)
assert digest == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
(output / "sha256.txt").write_text(digest + "\n")
print(digest)
PY
```

| Output | What to check |
| --- | --- |
| `$quick_root/env/` | `python -m pip check` reports `No broken requirements found.` |
| `run/input.bin` | The fixed three-byte input `abc`. |
| `run/sha256.txt` | One line containing the same SHA-256 value printed by the command. The assertion checks it before writing the file. |

This checks an import from the fresh editable installation and a deterministic
foundation operation. For the developer suite, install `.[dev]` and follow
[development and validation](../README.md#development-and-validation).

## Install an approved wheel profile

Choose the manifest by the intended workload, not by filename date. The default
Quickstart below remains bound to the November 15 profile for reproducibility.
For another approved combination, set `ALPHA_MANIFEST` explicitly to its reviewed
manifest and use its matching wheelhouse. The default OCI/offline combination
in `release/combination.json` is a separate selection; choosing it does not
change the Quickstart default. See [package combinations](package-combinations.md).

The wheel, publication and multi-repository Quickstart tools require a full
reviewed checkout. The foundation smoke also works from an extracted source
archive; its source-distribution docs do not include the release tooling.


Use Python 3.10+ with venv support, Bash and uv. Obtain a reviewed Core
checkout and the approved wheelhouse for the selected combination. The
`wheels/` directory in a pre-provisioned bundle is its wheelhouse.

Set `ALPHA_CORE_CHECKOUT` to the absolute path of that Core checkout and
`ALPHA_WHEELHOUSE` to the approved wheel directory. The default is the reviewed
[mac-metal-20261115-cef5e2ef1d22 manifest](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/release/mac-metal-20261115-cef5e2ef1d22.json). Set
`ALPHA_MANIFEST` to an absolute path when your workload specifies a different
reviewed manifest. Use the selected workload's table to set `alpha_packages`
and the Bash array `alpha_requirements`. This example selects Core CLI help.

<!-- quickstart-check: core-cli-profile -->
```bash
alpha_packages=alphacore-cli
alpha_requirements=(alphacore-cli)
```

### Install the selected profile

Run the following block in the same shell and from the checkout whose examples
you will use. The validator is called through `ALPHA_CORE_CHECKOUT`. The
commands leave the new environment active in that shell.

<!-- quickstart-check: install-wheel-profile -->
```bash
alpha_manifest="${ALPHA_MANIFEST:-$ALPHA_CORE_CHECKOUT/release/mac-metal-20261115-cef5e2ef1d22.json}"
quick_root="$(mktemp -d "${TMPDIR:-/tmp}/alpha-quickstart.XXXXXXXX")" &&
python3 -m venv "$quick_root/env" &&
. "$quick_root/env/bin/activate" &&
python "$ALPHA_CORE_CHECKOUT/scripts/package_combination.py" export \
  "$alpha_manifest" --wheelhouse "$ALPHA_WHEELHOUSE" \
  --packages "$alpha_packages" \
  --output "$quick_root/constraints.txt" --report "$quick_root/wheel-verification.json" &&
uv pip install --python "$VIRTUAL_ENV/bin/python" \
  --constraint "$quick_root/constraints.txt" "${alpha_requirements[@]}" &&
python -m pip check || {
  printf '%s\n' 'Wheel profile setup failed. Check the error above before running the workload.' >&2
  false
}
```

The export checks archive hashes, package metadata and RECORD before writing
`constraints.txt` and `wheel-verification.json`. Check `status: validated` and
`selected_packages` in the JSON report. The constraints carry absolute paths
and bind all six names covered by the manifest format. An omitted provider
points to an unavailable path. Retain the report and regenerate the constraints
if you move the wheelhouse.

## Run the CLI smoke

In the CLI environment created above, save the help from the installed program.

<!-- quickstart-check: core-cli-help -->
```sh
alpha --help > "$quick_root/alpha-help.txt"
cat "$quick_root/alpha-help.txt"
```

Success means exit status zero and a usage page listing `run`. The help file
demonstrates the provider-free command entry point. For a task execution, select
the Apollo profile and follow its Quickstart.

## Troubleshoot

| Symptom | Check |
| --- | --- |
| `ModuleNotFoundError: alphacore` or `alpha: command not found` | Check `command -v python` and `python -m pip show alphacore alphacore-cli` in the intended environment. The foundation and CLI are separate installs. |
| Validator reports a missing wheel, digest mismatch or invalid RECORD | Match the exact manifest and wheel set. Re-export into a new directory after replacing the wheel with the reviewed artifact. |
| Dependency resolution mentions `.not-selected` | Select the provider named by the extra, and export again with that provider included in `--packages`. |
| A wheel cannot be installed from a previous constraints file | Check wheelhouse paths and permissions. Regenerate the export if any referenced file moved. |
| A launcher prints help, but a live operation fails | Consult the owning application's guide for the required backend, API version and service configuration. |

## Repeat the default Quickstarts

From the AlphaCore checkout, use Python 3.10+, Bash, Git and uv. Pass the Git
checkouts for AlphaDiana, AlphaApollo and AlphaHebe, and the manifest and
wheelhouse from the same approved bundle. The checker executes shell blocks
from these checkouts, so use reviewed copies of the documentation.

```sh
python3 scripts/check_quickstarts.py \
  --diana /absolute/path/to/AlphaDiana \
  --apollo /absolute/path/to/AlphaApollo \
  --hebe /absolute/path/to/AlphaHebe \
  --manifest release/mac-metal-20261115-cef5e2ef1d22.json \
  --wheelhouse /absolute/path/to/approved/wheels \
  --output /absolute/path/to/new-quickstart-evidence \
  --offline
```

Omitting `--manifest` selects the November 15 manifest shown above. For a
historical run, use the checker and documentation from that run with its
matching manifest and wheelhouse. The [November 13 record](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/refactor/mac-metal-20261113.md#install-and-verify)
shows how to recover that manifest. `--offline` uses uv's populated cache for
ordinary dependencies. Omit that flag to use the configured package index.
Each path creates its own temporary virtual environment. Foundation uses the
editable Core checkout. The CLI, Diana, Apollo and Hebe use the profile's
approved wheels.

Pass a Hebe checkout containing the current Quickstart documentation and the
commit listed in the selected manifest's `packages.alphahebe.source.revision`.
The checker reads the marked commands from that checkout and runs them with
the matching revision's configs, examples and scripts in a temporary directory.
If the checkout is shallow, fetch the manifest's exact Hebe revision before
running the checker.

Read `report.json` in the output directory for the five pass/fail results,
checkout revisions, the Hebe workload revision, document hashes, Python and
package versions, and the selected manifest hashes. Each case directory
retains the extracted commands, execution log, environment metadata and the
key artifacts used to check the result. The four wheel-based paths also retain the manifest and
wheel verification receipt. Temporary environments are cleaned up after the
check. The command exits nonzero if any path fails.

When editing a default Quickstart, keep its `quickstart-check` comment directly
above the corresponding shell block. The checker executes those marked blocks
in order, including Core's shared wheel installation block, and checks the
resulting files and fields. Update the expected observations alongside
intentional changes to the example outputs. Live,
browser, container and GPU workloads have their own validation guides.

[Package combination reference](package-combinations.md) · [Artifact acquisition](artifact-distribution.md) · [Documentation index](README.md)
