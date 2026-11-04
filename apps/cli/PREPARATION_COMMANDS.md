# Apollo preparation commands

`alphacore_cli.math_preparation.main` presents the existing Math preparation interface and calls `alphaapollo.workflows.prepare_math.prepare`. `alphacore_cli.workbench_migration.main` presents the verified Workbench state-copy interface and calls `alphaapollo.task_service.migrate.migrate`, using that module's `application_directory` when no destination is supplied. Historical installed providers fall back to `alphaapollo.workbench.migrate` only when the canonical module is absent; missing provider dependencies remain errors.

Both commands parse help and reject malformed required arguments before importing Apollo. They preserve the original selection/defaults, output and refusal exit codes. Core owns no dataset, Workflow binding, migration locking, receipt or recovery policy. Apollo legacy module commands remain supported as forwards.

Five command checks passed with the real Apollo provider: cold help, missing Math output refusal, verified default-destination copying, idempotent repeat and nested-destination refusal. The Apollo owner suite separately passed 43 preparation and migration failure/recovery cases. The Workbench integration test explicitly requires Apollo; standalone CLI checks remain independently runnable.
