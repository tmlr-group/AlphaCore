# Native workspace capabilities

Use a deployment combination containing both the native observation index in
Diana and the matching Core foundation and GUI. A source or wheel combination
must include both changes.

| Capability | Owner and entry point |
| --- | --- |
| Index and inspect evidence | Diana indexes committed run rows and Studio, evaluator and assistant execution events. Research → Observation streams and `observation.query` use the scoped workspace API. |
| Explore evidence | Diana's Research assistant reads admitted evidence through the workspace. A provider, token budget and deadline are explicit per execution. |
| Route inference and correlate requests | AlphaCore serving routes OpenAI-compatible requests, scopes access by tenant and logs a request ID. Core records response IDs in generation metadata and Diana captures them with execution evidence. |
| Back up and recover evidence | Diana's private workspace bundle coordinates SQLite, observation rows, identity and selected source files. The dashboard restores into new destinations. |

```sh
alpha-evaluation-dashboard --results-dir ./results --doctor
alpha-evaluation-dashboard --results-dir ./results
```

Use **Observation streams** in Research to create a stream, collect committed
source events and advance the retained batches. Use the workspace CLI or HTTP
operation `observation.query` with a stream ID to read matching indexed rows.
Indexing uses workspace identity and starts no model requests.

A pre-migration deployment can export a private workspace bundle before
switching. Use the existing dashboard `--restore` command to open that bundle
in an empty directory. Schema 2 opens with an additive index-table migration.
Historical publication receipts remain readable. Create a new stream from the
original evidence to rebuild a native index. If the evidence exists only in a
legacy service, retain its data and export it with the deployment that created
it. A legacy engine volume snapshot alone cannot restore a Diana workspace.
Previously coordinated snapshots can supply their separate `native.bundle.json`.

Remove the legacy engine and observation destination arguments and the
`observations` key in the server policy when switching. Workspace roles and
the per-workspace results directory govern native observation access.
