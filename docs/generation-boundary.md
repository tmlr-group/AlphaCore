# Generation mechanism boundary

`alphacore.generation` owns the existing single-request/single-response contract,
capability declarations, token-native provenance and injected provider adapters.
Its base installation requires no model SDK, Torch, Ray, verl or application
package. `generation` and `codex-subscription` extras select optional SDKs.

Token IDs and sampling log probabilities remain provider facts; text endpoints
retain unknown token/provenance values and cannot become trainable through
re-tokenization. Batch ordering, identity checks, actual usage, tool-call
fragments and HTTP/stream cleanup retain their prior semantics. A cooperative
control may stop dispatch and close an owned stream/client; it does not prove
that remote computation stopped or interrupt a blocked filesystem operation.

## Explicit application admission

`fingerprint(*parts)` encodes the ordered string tuple as a compact JSON array
before hashing. Spaces and empty parts remain distinct. Its 16-character opaque
shape is unchanged. Newly computed values differ from the former space-joined
encoding; persisted historical values remain readable and are not rewritten.
Consumers that compare against an old value must explicitly bind a new profile.

An optional `local_profile` requires an explicit complete `ProfilePolicy`
implementation. Missing hooks fail before constructing a provider client. The
policy owns profile validation, local model identity, tool allowlists, resource
ceilings, deadline admission, response acceptance and the opt-in single-tool
request. Core only accepts its supported `parallel_tool_calls` transport option.
Applications supply their profile policy at composition; a direct Core caller
must select its own policy explicitly. There is no global policy registry or
reverse Core-to-Apollo import.

AlphaApollo owns prompt and workflow composition, solving and verification
policy, and local profile recipes. AlphaHebe owns training admission, selected
runtime integrations and the training lifecycle. AlphaCore also provides the
OpenPI client and the separately installed inference gateway.
[OpenPI client](../alphacore/generation/vla) ·
[Serving package](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/alphacore/serving/README.md)

## Validation

Select the exact installed combination in the
[compatibility register](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/development/compatibility.md). The extraction and SDK
checks below retain their original candidate scope.

<details>
<summary>Historical extraction and SDK acceptance</summary>

The extracted provider suite passed 120 tests on Python 3.13, including request
and batch identity, token/log-probability honesty, ordering, SDK serialization,
stream failures, cancellation, pool closure and incomplete-policy refusal.
Evidence: `p6-generation-provider313`. These deterministic tests do not establish
remote model or GPU equivalence. Apollo local-profile integration and independent
installed-wheel acceptance are required before consuming this provider cut.


The frozen `f2b602c` wheel also passed all 120 tests with OpenAI 2.54.0 in
an independent Python 3.13 environment (`p6-generation-independent-sdk313`).
Before installing that optional SDK, 115 tests passed and its five SDK checks
were explicitly skipped; a separate isolated probe verified wheel RECORDs and
actual generation origin with Apollo, Diana, Hebe, Torch, Ray, verl and OpenAI
all absent (`p6-generation-independent-origin313-verified`). The first origin
probe used the lighter component identity API instead of RECORD measurement;
its failure is retained, and the corrected probe uses `measure_package`.

The final Python 3.10 matrix exposed an OpenAI 3.44.0 response-construction
incompatibility: `dict[str, Any]` is reported as a class by Python 3.10's
inspection helper, but the SDK's protocol subclass check rejects that generic
alias. The tokenizer request now selects the SDK-supported plain `dict` response
type. JSON values remain uncoerced, and Core retains its existing exact integer
validation, context ceiling, reasoning-history rendering, and no-truncation
behavior. The focused provider checks passed 40 cases on each of Python 3.10
and 3.13, including actual SDK HTTP serialization and six malformed/exhausted
tokenizer replies that must never dispatch a completion. No SDK pin was changed.
Evidence: `core-sdk/py310-real-openai-generation` and
`core-sdk/py313-real-openai-generation`; frozen installed-wheel checks are recorded
separately with the exact artifact identity.

</details>

## Related runtime contracts

[Concurrency and cancellation](execution-concurrency.md),
[generation dispatch](generation-dispatch.md),
[process records](process-records.md) and
[process-group settlement](process-group-settlement.md) describe resource ownership,
admission, cancellation and cleanup.
