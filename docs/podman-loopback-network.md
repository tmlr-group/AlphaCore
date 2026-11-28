# Explicit Podman loopback transport

An operator can opt a Podman sandbox into slirp4netns access to a host service
that remains bound to loopback:

```python
from alphacore.execution.sandbox.base import SandboxProfile

profile = SandboxProfile(
    name="owned-loopback-client",
    kind="podman",
    image="operator-selected-image",
    network=True,
    podman_network_mode="slirp4netns:allow_host_loopback=true",
)
```

`PodmanBackend` forwards the option to `run_container`, which emits exactly
`--network slirp4netns:allow_host_loopback=true`. This is the only accepted
explicit mode. `host`, arbitrary network names, and conflicting `network=False`
profiles fail before container creation. Docker and local-subprocess profiles
cannot carry this Podman-specific option. Direct `run_container` callers receive
the same mode and explicit-network-grant checks.

Defaults are unchanged: `network=False` emits `--network none`; `network=True`
with no explicit mode retains Podman's own default network choice. Existing
positional profile arguments retain their meaning because the new optional
field is appended to the dataclass. No host mount, port publication, GPU grant,
or host network namespace is introduced by this option.

The grant permits host-loopback access through slirp4netns; it is not a
destination allowlist. The application owns endpoint restrictions, request
budgets, service identity, and cleanup. Use the slirp gateway address from the
container, not its own `127.0.0.1`. The host service continues to bind only to
`127.0.0.1`; this option does not change the service binding. The operator must
verify the selected rootless Podman/slirp4netns runtime and actual connectivity
on the target host. Argument and profile tests do not establish that live path.

Select a reviewed Core wheel and combination supporting this profile option
before changing a consumer deployment. Historical combination defaults and their qualification evidence are
not rewritten. Consumer pinning, installed-wheel validation, and Linux runtime
acceptance remain separate checks.

Serializing a profile with `dataclasses.asdict` now includes
`podman_network_mode: None` even for default profiles. Consumers that hash the
complete profile must record a newly computed policy identity; historical policy
digests should not be relabeled as byte-identical.

## Historical acceptance

<details>
<summary>Original profile and transport regression checks</summary>

Mac source regression checks passed all 345 execution tests on Python 3.10 and
3.13. These include 22 added cases for allowed/default/invalid configurations,
profile-to-backend forwarding, and rejection before launch. No live Podman
container, Linux service, model, or GPU was used by those checks.

</details>
