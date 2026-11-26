# Native VLA execution support

Core owns reusable mechanisms; Apollo owns benchmark/model behavior and Diana owns evaluation.

`alphacore.execution.owned_process.run_process_group` accepts an optional
`cancelled` callback. Cancellation raises `InterruptedError` after the owned
process group has been settled. Consumers requiring cancellation check
`PROCESS_GROUP_API_VERSION >= 2`. Consumers requesting the opt-in whole-group
termination grace with `terminate_group=True` check `PROCESS_GROUP_API_VERSION
>= 3`. Existing calls keep leader-only termination grace.

The OpenPI and RoboDojo CLI entry points expose batch limit, collection window,
pending limit, request timeout, native harness endpoint and statistics output.
Unspecified options are omitted so the provider retains its defaults. OpenPI's
benchmark selection and RoboDojo's server identity are forwarded to Apollo.
Core does not load models or interpret benchmark scoring.

RGB evidence uses inexpensive lossless PNG compression. Decoded pixels are
unchanged, while encoded bytes and their artifact digests can change. Hash the
actual returned content; an earlier PNG byte digest is not a pixel identity.

These mechanisms are consumed by the coordinated Direct VLA migration in Apollo
and Diana. Install the qualified provider/consumer combination rather than mixing
an older Core process API with the new execution adapter.
