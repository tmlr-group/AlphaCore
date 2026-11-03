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

An optional `local_profile` requires an explicit complete `ProfilePolicy`
implementation. Missing hooks fail before constructing a provider client. The
policy owns profile validation, local model identity, tool allowlists, resource
ceilings, deadline admission, response acceptance and the opt-in single-tool
request. Core only accepts its supported `parallel_tool_calls` transport option.
The legacy Apollo OpenAI facade supplies Apollo's unchanged policy automatically;
a direct Core caller must select its own policy explicitly. There is no global
policy registry or reverse Core-to-Apollo import.

Apollo keeps prompt/workflow composition, solving/verification policy and local
profile recipes. Hebe consumes native generation facts through Apollo's optional
public runtime port; its training lifecycle remains outside Core. VLA adapters
and serving launchers are a separate remaining migration slice.

## Validation

The extracted provider suite passed 120 tests on Python 3.13, including request
and batch identity, token/log-probability honesty, ordering, SDK serialization,
stream failures, cancellation, pool closure and incomplete-policy refusal.
Evidence: `p6-generation-provider313`. These deterministic tests do not establish
remote model or GPU equivalence. Apollo local-profile integration and independent
installed-wheel acceptance are required before consuming this provider cut.
