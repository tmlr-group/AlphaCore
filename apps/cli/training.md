# Training and checkpoint command ownership

The Core interaction package exposes `alpha-hf-grpo`, `alpha-native-grpo`,
`alpha-off-policy`, `alpha-pretrain`, `alpha-checkpoint-map` and
`alpha-checkpoint-parity`. Install the optional `training` extra for Hydra and
the separately validated Hebe/native-engine environment for actual training.
Core base and ordinary command imports require no training libraries.

Commands resolve `alphahebe.improvement_service.api` version 1 and invoke its
exact callable exports. The service supplies Hydra resource URIs without loading
a trainer. Older Hebe installations use their existing versioned training ports
only when the service module is absent; a broken dependency, missing operation,
or incompatible service version is reported without falling back.

HF and native rollout retain their API version 1 behavior. Existing Hydra config names
are `hf_grpo` and `ppo_trainer_sokoban`; off-policy defaults to `sft` with explicit
`--config-name dpo` for paired-preference training. Config objects are passed
unchanged to the owner. Native configuration retains the historical `alphaapollo`
keys; off-policy uses Hebe's `alphahebe` keys. Do not interchange these namespaces.

Megatron keeps its native argument parser. Core contributes the existing
architecture/dataset/forward selector declarations through an explicit callback;
Hebe owns tokenizer validation, native config conversion, component selection
and training. The program-start timestamp is captured before heavy imports.
The supported selectors are the current Hebe interface, including `--diff-t-min`.

Mapping and parity commands call Hebe's public converter and numerical functions.
Parity requires explicit decoder dimensions when enabled. No executed checks
produces a nonzero SKIP, and missing fixtures never count as a pass.

On Python3.13.18, 39 command/provider/import tests passed before the subsequent
data-builder additions. They verify version failures, object identity, native
argument callbacks, export arguments and absent-result exit behavior. They do
not execute CUDA training. Installed native CPU/configuration validation is
recorded separately by the Hebe owner and in final combination acceptance.

Historical bundled Hydra recipe names remain aliases: `ppo_trainer_hf` maps to
`hf_grpo`, `alphaapollo_on_policy` to `native_on_policy`, and
`sft_trainer_informal_math` / `dpo_trainer_informal_math` to `sft` / `dpo`. Both
`--config-name NAME` and `--config-name=NAME` (including `-cn` and `.yaml`) work.
Explicit `--config-path` or `--config-dir` disables this translation so caller
recipes keep their own names. Ordinary Hydra overrides remain unchanged.
