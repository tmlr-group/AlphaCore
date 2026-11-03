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
and tool adapters. Those adapters use the same Core entry classes through thin
compatibility imports; no second model schema or implementation remains there.

Existing JSON bytes, enum values, entry hashes, ranking/tie ordering, run versus
persistent visibility, and Mem0 `alphaapollo_*` version-1 metadata are preserved.
Those historical field names identify a wire format, not the implementation
owner. A durable record is admitted only when its metadata and exact content
identity agree. Writes use `infer=False`; the transport cannot rewrite content
or silently invoke a second language model. Backend errors remain visible.

This migration preserves existing behavior; it does not add a new durable store,
transactional cache, or authentication scheme. Existing WorkingMemory has no
public deletion/expiry API, and the provider adapter has no verified deletion
receipt yet. Their lifecycle/deletion acceptance remains open in P6. Real Mem0
provider persistence also needs its explicit optional integration run; an injected
client test is not evidence of a running Mem0/Chroma installation.

The first independent Core slice passed 23 tests on Python 3.13.18 with Pydantic
2.14.2 and NumPy 2.5.4, with no application installed. These cover scope filters,
exact-content persistence requests and refusal, corrupted metadata, semantic
ranking, lexical bounds, tier fusion, and application-supplied entry gates.
