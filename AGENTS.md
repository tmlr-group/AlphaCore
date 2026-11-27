# AlphaCore

## Responsibilities and entry points

- **AlphaCore:** reusable generation, execution, environment/simulator, memory,
  storage and identity/access mechanisms; CLI/GUI/TUI and inference serving.
- **AlphaApollo:** agent task solving, reasoning/search/online checks, domain
  tools/prompts/workflows, task grants/approvals, execution records and recovery.
- **AlphaDiana:** dataset preparation/splits, benchmark protocols, baseline/harness
  integrations, evaluation scheduling/scoring/validity, evidence and reports.
- **AlphaHebe:** artifact/model optimization, training algorithms and sampling,
  budgeted candidate search/selection/promotion, lineage and durable history.

- Start task solving in Apollo, benchmark evaluation in Diana, and agent
  improvement in Hebe. Hebe may call Diana for evaluation; Diana may invoke Apollo
  as an evaluated subject. Core interfaces delegate to the application owner;
  downstream providers are optional for the selected method.
- Integrate baseline agents (Pi, OpenCode, DeepSeek Harness and domain agents) in
  Diana: registration, configuration, runtime adapters, invocation and evidence.
  Reuse upstream runtimes and Core mechanisms; Diana evaluates Apollo through its
  documented public execution APIs.
- Applications own configuration, prompts, runtime skills, policy, grants, memory
  contents/retention and operational records. Core's foundation stays independent
  of application providers. Diana's dataset SDK is usable without evaluation.

## Local rules

- Keep `alphacore` independent of application providers and optional SDKs;
  load optional integrations only when selected.
- Keep CLI, GUI, TUI and serving separately packaged. Preserve public contracts,
  defaults, identity checks, resource ownership and cleanup when changing mechanisms.
- Use the current [boundary guides](docs/README.md) and [package map](README.md#repository-layout)
  to place code; existing file locations do not establish ownership.

## Development workflow

- Select and read the full workflow through [SKILLS.md](SKILLS.md).
  Apply the target repository's own policy and authorized delivery scope.
- Preserve unrelated work and dependency pins. Skill availability does not
  authorize remote writes, merges, deployments or additional experiments.

## Validation and delivery

- Prose: check the diff, links and accuracy; instruction changes also need
  representative workflow scenarios.
- Source changes: run affected tests and static checks; broaden to the relevant
  suite when impact is broad. Foundation commands:
  `python -m pytest tests -q -ra`, `ruff check alphacore tests scripts`,
  `ruff format --check alphacore tests scripts`.
- Public-contract or dependency-pin changes also need affected consumer checks.
- Validate applications in their own packages:
  [CLI](alphacore/interfaces/cli/README.md), [GUI](alphacore/interfaces/gui/README.md),
  [TUI](alphacore/interfaces/tui/README.md), [serving](alphacore/serving/README.md).
  Packaging/provider changes also need applicable installed-wheel and real-provider
  checks; keep live profiles opt-in and report uncovered platforms.
- Bind evidence to the candidate and environment; record failures, skips and limits.
  Follow the [foundation validation guide](README.md#development-and-validation)
  and the package-specific guides above.
