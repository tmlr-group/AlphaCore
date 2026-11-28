# Alpha command-line application

This optional application is packaged separately from the Core foundation and
from all three backend systems. Help and syntactic argument parsing work without
backend installation. Domain validation uses the corresponding public provider.
The initial `run` operation uses Apollo's public execution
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
`python -I alphacore/interfaces/cli/scripts/check_apollo.py` to exercise the actual public API and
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

Evaluation run/batch output also accepts Diana's explicitly declared continuous
score contract. It prints the primary metric (for example `recall_at_budget`)
and named benchmark metrics, rather than formatting nullable Accuracy/Pass@k
fields. An absent measurement is printed as `not measured`; a measured zero
remains zero. Existing binary summaries keep their original presentation. This
application selects the display from provider metadata and computes no scores.

`alpha-optimize`, `alpha-replay`, `alpha-model-evaluate`,
`alpha-improvement-pipeline`, `alpha-runs`, and `alpha-dpo-reference` use the
compatible optional Hebe provider. See [improvement commands](IMPROVEMENT_COMMANDS.md)
for the public operations and history behavior. Help and parser validation do
not require a training installation. The real history integration test requires
Hebe; it is reported separately when testing a provider-free CLI installation.

## Serving and robotics utilities

`alpha-openpi-serve`, `alpha-robodojo-serve`, `alpha-sam3-serve`,
`alpha-bio-mcp`, `alpha-state-image`, and `alpha-robotics-containers` compose
Apollo serving API version 1. All six support help without Apollo, NumPy, JAX,
Torch, MCP, or simulator imports. Execution requires the matching provider and
its declared environment. OpenPI checkpoint admission, RoboDojo loopback policy,
Bio tool defaults, STATE identity verification and container recipes remain
Apollo-owned; the commands do not select alternative defaults or bypass guards.
Container arguments following `--` remain an explicit argv tuple.

The OpenPI and RoboDojo CLI entry points expose batch limit, collection window,
pending limit, request timeout, native harness endpoint and statistics output.
Unspecified options are omitted so the provider retains its defaults. OpenPI's
benchmark selection and RoboDojo's server identity are forwarded to Apollo.
Core does not load models or interpret benchmark scoring.

Use the qualified Core/Apollo/Diana combination for native VLA execution.
Its process API and execution adapter must be compatible.

OpenPI forwards an explicit `--policy-seed` and optional
`--policy-rng-advance N` to Apollo. Positive advancement requires a seed and
restores N key splits without model inference. Omitted options preserve the
provider defaults; use the jointly validated Apollo/Core CLI artifacts.

The independent command profile passed 103 tests, with two separately reported
optional Apollo/Hebe integration modules. Six subprocess help checks reject
imports of business and model packages. Routing, provider-version refusal,
provider validation, output fields and failure exit status are covered. Actual
GPU serving and native robotics execution require their platform gates; passing
the parser profile does not establish those capabilities.

## Canonical provider requirement

Command execution requires canonical Apollo or Diana/Hebe 0.2.x providers from
the approved offline combination. CLI 0.2.3 admits Apollo 0.3.0 (`>=0.3.0,<5.0.0.dev0`)
and retains historical canonical Apollo 3.x/4.x development wheels. Earlier canonical clients
selected Apollo 4.x. Historical provider paths are not tried. Optional `apollo`,
`diana`, and `hebe` extras express the supported ranges; ordinary import and help
do not load providers. Execution still checks the provider's public API version.
See [the migration map](../../../docs/migrations/canonical-only-clients.md).


### Agent preparation and versioned evaluation campaigns

The evaluation CLI delegates software preparation and campaign execution to Diana:

```sh
alpha-eval prepare-agent config.yaml --cache-dir ./agent-cache
alpha-eval campaign-plan campaign.yaml --output ./campaign-plan.json
alpha-eval campaign-run ./campaign-plan.json --frozen
```

`prepare-agent` prints the software receipt as JSON. `campaign-plan` prints the
expected sample population and variant identities. Its optional output contains
private frozen execution inputs, with credentials retained as environment references.
`campaign-run` uses Diana's normal Runner, score store and recovery rules. Diana's
campaign concurrency limit applies to actual attempts across all variants.

These commands require a Diana provider implementing `prepare_agent`, `plan_campaign`
and `run_campaign`. Older providers receive an actionable capability error. CLI
help remains available without importing Diana or optional evaluation runtimes.
