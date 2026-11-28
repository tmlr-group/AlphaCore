# Shared environment contracts

The optional `records`, `robotics`, and `bio` extras expose existing artifact
and environment records without importing Apollo, Diana, Hebe, simulators,
training engines, or evaluator policies. Foundation installation still has no
runtime dependencies.

- `alphacore.artifacts.schemas` owns serializable content references and strict
  JSON-value validation.
- `alphacore.environments.robotics` owns backend-neutral records, capabilities,
  orientation and geometry. Historical `alphaapollo.robot_episode.v1` markers
  retain their wire meaning. No benchmark case catalog is moved here.
- `robotics._libero_initial_states` owns the single process-wide loading lock
  and scoped NumPy safe-global allowance. All consumers must forward to this
  implementation to share that lock.
- `robotics.sources.source(name, default_root=...)` accepts a caller-owned source
  root and honors `ALPHACORE_ROBOTICS_SOURCES` when set. Apollo's wrapper
  supplies its original checkout root; Diana supplies its own root.
- `bio.state_model` verifies model/checkpoint/runtime bindings. Public dataset
  mappings and split membership remain Diana-owned; selected recipe YAML stays
  with the application that selects it.
- `bio.state_receipts` verifies published output bytes against an explicit
  expected seed and checkpoint. It does not select an experiment model or seed.
  Apollo's legacy convenience entry point supplies its historical defaults.

## RGB evidence

RGB evidence uses inexpensive lossless PNG compression. Decoded pixels are
unchanged, while encoded bytes and their artifact digests can change. Hash the
actual returned content; an earlier PNG byte digest is not a pixel identity.

## Historical acceptance

At extraction on 2026-11-04 (Asia/Hong_Kong), 133 Core tests passed on Mac arm64
Python 3.13.18, including migrated record/geometry/model contracts, receipt
tamper rejection, and forbidden-business-import checks. Cross-repository
consumer cutover and final wheel combinations remain separate acceptance gates.
