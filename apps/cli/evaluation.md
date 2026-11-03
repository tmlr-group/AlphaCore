# Evaluation command presentation

The `alphacore_cli.evaluation` package owns the Click/argparse presentation for
evaluation commands, campaign inspection, one-task rollouts, protected measurement
data/calibration/reporting, and Bio preparation. Install the CLI `evaluation` extra
for Click, and separately install the Diana wheel from the validated system
combination. The CLI contains no evaluator, dataset builder, or runner implementation.

All command modules support `--help` without importing Diana, Apollo, or Hebe.
After parsing they require version 1 of the selected public Diana command API.
Missing providers, missing nested dependencies, and incompatible versions have
different actionable diagnostics. No service, worker, or directory starts on import.

Entrypoints supplied by the distribution are:

| Command | Callable |
| --- | --- |
| `alpha-eval` | `alphacore_cli.evaluation.commands:main` |
| `alpha-eval-campaign` | `alphacore_cli.evaluation.campaign:main` |
| `alpha-eval-single` | `alphacore_cli.evaluation.single_rollout:main` |
| `alpha-measure-build` | `alphacore_cli.evaluation.measurement_data:main` |
| `alpha-measure-evaluate` | `alphacore_cli.evaluation.measurement_evaluation:main` |
| `alpha-measure-calibrate` | `alphacore_cli.evaluation.measurement_calibration:main` |
| `alpha-bio-perturbhd` | `alphacore_cli.evaluation.bio_perturbhd:main` |
| `alpha-bio-snapshot` | `alphacore_cli.evaluation.bio_snapshot:main` |

The old Diana entry modules forward here after installing its `cli` extra. Existing
flags, repeated argument handling, structured rollout failures, calibration return
codes, campaign defaults, and Bio readiness statuses are retained. Bio's accepted
representative unit remains provider-owned; it is validated after parsing so help
does not load scientific dependencies. Campaign help likewise leaves the manifest
default to the provider rather than copying a benchmark recipe into Core.

The `alpha-data` dispatcher (`alphacore_cli.evaluation.data:main`) also owns the
thirteen historical prepared-data and robotics catalog parsers. Its top-level
help needs no backend. A selected builder reads its format choices, suite catalog,
source revision, and output-root defaults from Diana preparation API version 1;
that builder's detailed help therefore requires the public data provider. Core
does not copy benchmark catalogs or source pins. Catalog generation/checking and
persistence remain public Diana operations.
