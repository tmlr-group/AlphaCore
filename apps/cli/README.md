# Alpha command-line application

This optional application is packaged separately from the Core foundation and
from all three backend systems. Help and argument validation work without any
backend installed. The initial `run` operation uses Apollo's public execution
API; evaluation criteria, optimization and training remain backend policy.

Install `alphacore-cli` and an Apollo build from the validated four-repository
wheel combination. Do not substitute unrelated packages from a public index.

```sh
alpha --help
alpha run --config run.yaml --task-id example-1 \
  --problem 'Compute the requested result.' --output-dir runs/example-1
```

The output directory must be new or empty. Apollo validates the configuration,
runs the existing workflow engine and persists its authoritative trajectory.
The CLI prints a JSON summary with status, answer, known or unknown usage and
the trajectory path. It never resumes an old run implicitly or scores an answer.
An execution failure has a nonzero exit code. Ctrl-C requests cancellation and
returns 130; backend cleanup and termination guarantees remain with Apollo.

The first operation does not replace every historical command. Existing CLI
and GUI entry points are migrated separately with their compatibility tests.

`scripts/check_wheel.py` builds and installs the CLI alone in a fresh environment.
After installing exact Core, Apollo, and CLI wheels, run
`python -I apps/cli/scripts/check_apollo.py` to exercise the actual public API and
workflow outside the repositories, including trajectory persistence, rejection
of output replay, and forbidden evaluation/optimization imports.

On 2026-11-04 (Asia/Hong_Kong), this installed-wheel check passed on Mac arm64
Python 3.13.18 with Core `04438e2`, Apollo `045f5dbc`, and CLI `4c9a6a8`.
The model transport was Apollo's deterministic fake backend. This demonstrates
the real cross-package execution seam, not live inference quality or final
namespace migration; that Apollo candidate still contained the legacy Hebe copy.

The optional `alpha-hf-grpo` launcher preserves the legacy Hydra argument and
override syntax. Install the `training` extra and the matching Hebe/native verl
environment before using it. The launcher composes Hebe's `hf_grpo` package
configuration and sends that exact object to Hebe HF training API version 1.
Training objectives, defaults, environment inputs and device allocation remain
Hebe-owned. `--cfg job` inspects the composed configuration without starting
training. The ordinary `alpha --help` remains independent of training packages.

```sh
alpha-hf-grpo --cfg job trainer.total_training_steps=2
```

## Evaluation and improvement commands

The optional evaluation presentation extra provides `alpha-eval`, `alpha-data`,
`alpha-analysis-action-space`, `alpha-analysis-behavior`, `alpha-analysis-gpqa`,
`alpha-evox-catalog`, `alpha-math-pack`, and `alpha-math-evaluate`. Install the
compatible Diana provider and its workload extras to execute them. The model,
benchmark, dataset, and scoring decisions remain Diana operations.

`alpha-optimize`, `alpha-replay`, `alpha-model-evaluate`,
`alpha-improvement-pipeline`, `alpha-runs`, and `alpha-dpo-reference` use the
compatible optional Hebe provider. See [improvement commands](IMPROVEMENT_COMMANDS.md)
for the public operations and history behavior. Help and parser validation do
not require a training installation. The real history integration test requires
Hebe; it is reported separately when testing a provider-free CLI installation.
