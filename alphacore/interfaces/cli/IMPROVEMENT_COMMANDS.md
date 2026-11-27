# Improvement command ownership

The `alphacore_cli.improvement` package owns the argument declarations, command dispatch and terminal output previously embedded in Hebe. Each `main` accepts an optional argument list and imports the operation provider only after parsing, so `--help` works without Hebe or training dependencies.

Operations resolve through `alphahebe.improvement_service.api` version 1.
The facade returns the existing callable/class and owns no second job state.
Missing service modules, dependency failures and incompatible service versions
produce an error. Install a Hebe provider exposing the declared service version.

| Core module | Hebe service operation |
| --- | --- |
| `optimize` | `optimize_diana_file` |
| `replay` | `replay_diana_execution` |
| `model_evaluation` | `DianaModelEvaluator.replay` |
| `pipeline` | `load_pipeline_config` and `run_pipeline` |
| `runs` | `RunRepository`, `RunHistory`, history/restoration operations |
| `dpo_reference` | `prepare_reference_cache` |

Legacy `python -m alphahebe...` modules remain thin forwards. Argument names, defaults, JSON output, protected-token environment lookup, replay idempotency, and history restoration behavior are preserved. Recipe-relative path resolution, trusted execution construction, optimization, reference-cache identity checks, and durable history operations remain Hebe domain responsibilities.

Provider-independent checks cover cold help and argument validation. The history command tests use a real local Hebe repository, verify exact payload readback and restoration receipts, and do not run a target. Hebe retains producer/model, recipe portability, and replay boundary tests. CPU forward tests do not establish GPU or distributed training availability.
