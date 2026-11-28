# Scoped memory ownership

Core owns the existing immutable entry/scope/provenance contracts, deterministic
content identities, process-local semantic index, bounded lexical retrieval,
tier fusion, provider registry, and exact-content Mem0 transport. Install
`alphacore[memory]` for the numerical and schema dependencies. Optional
`alphacore[mem0]` and `alphacore[memory-embeddings]` add the respective providers;
base Core imports do not require these dependencies or any application.

Applications choose namespace/task/run identifiers, contents, access grants,
contamination gates, persistent configuration, and retention. The scope fields
are filtering inputs, not authenticated credentials. Sharing a backend does not
grant another caller permission to choose another application's scope. Apollo
retains its workflow memory composition, journals, profiles, scratchpad paths,
and tool adapters. Applications compose the Core entry classes through their
public interfaces; consult the selected consumer revision for its module layout.

Existing JSON bytes, enum values, entry hashes, ranking/tie ordering, run versus
persistent visibility, and Mem0 `alphaapollo_*` version-1 metadata are preserved.
Those historical field names identify a wire format, not the implementation
owner. A durable record is admitted only when its metadata and exact content
identity agree. Writes use `infer=False`; the transport cannot rewrite content
or silently invoke a second language model. Backend errors remain visible.

## Retention and shutdown

`WorkingMemory`, `TieredMemory`, and `Mem0MemoryAdapter` accept an optional
`expires_on` on writes. The date is inclusive in UTC. Expiry is stored separately
from the serialized entry and its identity. Ordinary duplicate writes preserve
the expiry of an existing record. The working index purges expired entries and
vectors during access. The local Mem0 provider filters expired records on recall
and keeps them available for exact deletion.

`delete(entry)` removes all exact active records for that entry and returns
whether any record was removed. The tiered implementation removes from the
provider before removing from its own index. The caller authorizes access to the
entry's scope and manages independent journals, historical records, other
processes' caches, and replays separately. For example, explicitly rehydrating
an entry from a retained application journal can populate a new working index.

A configured Mem0 adapter owns its provider. Use it as a context manager or
call `close()` to release owned resources. An adapter wrapping a caller-supplied
client borrows the client by default. Repeated close calls are safe and operations
on a closed adapter raise an error. The required `SharedMemory` protocol remains
write, query, and deduplication for providers with their own lifecycle contract.

## Real local provider acceptance

These earlier persistence checks do not qualify the deletion, expiry or close
APIs above. Select a [combination record](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/development/compatibility.md) for the
actual provider and consumer artifacts being installed.

<details>
<summary>Historical independent foundation and Mem0 checks</summary>

The first independent Core slice passed 23 tests on Python 3.13.18 with Pydantic
2.14.2 and NumPy 2.5.4, with no application installed. These cover scope filters,
exact-content persistence requests and refusal, corrupted metadata, semantic
ranking, lexical bounds, tier fusion, and application-supplied entry gates.

The installed Core `3e1e5be716c89eeb78015a0ff2bfdc9e3e4847a9` wheel passed the
real Mem0 `2.0.11` and Chroma `1.5.9` test on Python 3.12.14 and macOS arm64.
The independent test uses the public backend registry and configured
OpenAI-compatible embedding endpoint. Only the embedding response is deterministic;
Mem0, Chroma, persisted SQLite files, and the Core adapter execute normally.
All vectors are identical deliberately: this tests persistence and scope rules,
not embedding quality. The configured LLM endpoint rejects requests, and no LLM
request occurs with `infer=False`.

Four separate Python processes verify write/reopen, exact serialized entry and
historical metadata, run/task/namespace filtering, persistent cross-run records,
deduplicated recall, rejection of modified entry identity, and propagation of an
embedding-provider error. The test sets `MEM0_DIR` inside its temporary workspace
and disables Mem0/Chroma telemetry. The owned HTTP server is closed and joined.
Install the exact provider dependencies and the Core wheel, then run:

```sh
python -m pip install 'mem0ai==2.0.11' 'chromadb==1.5.9' pytest
ALPHACORE_TEST_MEM0=1 python -I -m pytest -q tests/memory/test_mem0_real.py
```

The same actual provider configuration passed Apollo
`7bc96fc2`'s `BioMemorySession` and its canonical `WorkflowMemorySession` in
four additional processes. A new journal recalled an accepted observation after
restart, while a different task, namespace, or run received no run-lifetime
record. Explicit `cross_run=True` persisted an observation for a future run.
This exercised 26 local embedding requests and zero LLM requests. It did not
exercise a paid provider, semantic embedding quality, or new deletion/expiry APIs.

</details>
