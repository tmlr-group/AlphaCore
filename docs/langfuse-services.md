# Optional Langfuse storage services

Core owns an explicit rootless Podman profile for Langfuse 4.77.0. Diana's native
workspace owns observations, reviews, datasets, experiments and official results.
The six services provide an optional storage/index backend. Opening the GUI or
importing Core/Diana starts no containers. Native offline inspection works without
the services, Node, the Langfuse SDK or an external model connection.

## Install and start

Install the compatible Core, GUI and Diana wheels. The tested engine host is
Linux with rootless Podman 3.4.4. The packaged `langfuse-images.json` fixes six
registry digests for web, worker, Postgres, Redis, ClickHouse and MinIO. Changing
a release label alone does not qualify a different set of images.

```bash
python -m alphacore.services.langfuse --directory ./engine init
python -m alphacore.services.langfuse --directory ./engine start --pull
python -m alphacore.services.langfuse --directory ./engine doctor
```

`init` creates a new private directory and random backend credentials. It does
not call Podman. `start --pull` explicitly admits missing image downloads;
`start` without that option requires the immutable images to exist already.
Retained containers must match both the expected image ID and service settings.
An unsuccessful start retains the owned resources for inspection and recovery.

Only `127.0.0.1:19300` (web/API) and `127.0.0.1:19090` (media) are published.
Choose alternate unprivileged ports at initialization with `--web-port` and
`--media-port`. Shared pod addresses keep Postgres, Redis, ClickHouse and worker
ports private. Health checks require database/blob readiness, the exact web
release and worker readiness. `doctor` reports running state separately from
readiness. Service memory limits are web 4 GiB, worker/ClickHouse 2 GiB each,
and the other services 512 MiB each; these are admission limits, not measured
steady-state usage.

Configuration and credential files use mode 0600 under a 0700 profile directory.
Container environment files contain the backend keys; keep the profile and its
snapshots private. Browser clients receive no backend keys. Native GUI identity
and backend project identity remain separate authorities with an explicit
server-side binding. This profile does not configure multi-workspace mirroring.

The packaged GUI can expose read-only health for its explicitly selected default
workspace:

```bash
alpha-evaluation-dashboard --results-dir ./results --engine-profile ./engine --doctor
alpha-evaluation-dashboard --results-dir ./results --engine-profile ./engine
```

Use the actual dashboard `--help` for its existing authentication and workspace
registration options. `--engine-profile` adds `engine.status` and doctor data;
it does not start, stop or publish anything. Other registered workspaces receive
`configured: false`. Service lifecycle commands are operator CLI operations.

## Snapshot, restore and upgrade

```bash
python -m alphacore.services.langfuse --directory ./engine stop
python -m alphacore.services.langfuse --directory ./engine backup --output ./snapshot
python -m alphacore.services.langfuse --directory ./recovered restore --snapshot ./snapshot
python -m alphacore.services.langfuse --directory ./recovered start
```

Stop releases published ports and retains owned volumes. Backup requires all
six service writers stopped. It exports the four volumes plus private profile
configuration, with byte sizes and SHA256 digests. The aggregate admission is
4 GiB; each volume archive permits at most 100,000 entries and 4 GiB expanded
content. Unsafe archive paths/links and unsupported file types are rejected.
Archives are imported through Podman into newly created volumes, never extracted
into the host checkout.

To include native state, first use Diana's existing private governance backup
owner with canonical job quiescence. Hold native writers stopped through the
engine snapshot. Supply its bounded JSON bundle using `backup --native-bundle
./native-backup.json --native-quiesced`. That flag records the operator's declared
native cut; Core cannot stop Diana jobs itself. Native and engine cuts are
recorded separately. Restore copies the exact native bundle; Diana remains its
restore owner. Restore identity mappings require an explicit trusted rebind.

Restore verifies every inventory digest and archive before creating its new
destination. It preserves backend project/key identity but gives the recovered
profile and volumes new ownership IDs. An operation lease excludes concurrent
start/stop/backup throughout imports. An interrupted restore remains blocked
after reopening; recover into another empty destination. Restore dispatches
no model, benchmark, evaluator, export or notification job.

The supported upgrade is a staged 4.76.0 to 4.77.0 recovery:

```bash
python -m alphacore.services.langfuse --directory ./upgraded upgrade --snapshot ./old-snapshot
python -m alphacore.services.langfuse --directory ./upgraded start --pull
```

The original profile must stay stopped because restored profiles retain its
ports. The target images come from the packaged immutable lock. New volumes
receive the old snapshot; the new service performs its ordinary migrations.
Keep the original snapshot for rollback by restoring it into a separate empty
4.76.0 profile. In-place downgrades and unqualified release transitions are
rejected. No global container or volume cleanup runs.

## Observation transport and capability

`alphacore.observability` provides bounded OTLP/HTTP JSON publication and cursor
reads through `/api/public/v2/observations`. A request contains at most 100 spans
and 2 MiB. It uses fresh server credential references, no ambient proxy,
redirect or automatic retry. A 2xx receipt still requires visibility
reconciliation; partial acceptance and transport uncertainty remain explicit.
Callers own the public projection, source IDs, durable queue and reconciliation.
This transport does not by itself connect native live capture or create a queue.

The tested pairs are server 4.77.0 with official Python SDK 5.2.0 / OTel SDK
1.45.2, and the dependency-free Core JSON transport. The JSON conformance probe
published 105 constructed observations, read three cursor pages, verified exact
IO and parent IDs, and verified same-ID replay retained 105 unique observations.
No model request was involved.

Telemetry, Halo/in-app agent, Gateway, SMTP, batch export and enterprise features
are disabled in the default profile. Native auth, masking, operation history and export
belong to their existing owners. They do not activate upstream EE roles, audit,
retention, SSO/SCIM/management APIs, IAM export, Government/FIPS or customization.
The configuration follows `langfuse/langfuse@be1ddf5/docker-compose.yml`; the
packaged `LICENSE.langfuse` retains its MIT notice. No EE code is copied.

## Native publication queue and inspection

Diana 0.2.2 consumes Core 0.1.3 and GUI 0.2.4 for a durable remote index queue,
source-bound public IO/media, immutable model-price catalogs and evaluator
activation/backfill. [Diana's lifecycle guide](https://github.com/tmlr-group/AlphaDiana/blob/main/docs/native-observation-lifecycle.md)
describes the shared GUI/HTTP/Python/CLI/MCP operations and bounds.

`alpha-evaluation-dashboard --observation-targets TARGETS.json` accepts only
server-owned destination/project/credential-reference bindings. Authenticated
workspace policy grants those target names under `observations`; browser clients
cannot submit hostnames or keys. `--observation-interval SECONDS` opts into default
workspace indexing with a freshly revalidated `DIANA_OBSERVATION_TOKEN`.
`--evaluation-interval SECONDS` similarly opts into durable evaluator admission
with `DIANA_EVALUATION_TOKEN`. Both default to zero; the corresponding
`--observation-token-ref` / `--evaluation-token-ref` options change the service
credential reference. Model dispatch additionally requires an explicitly
budgeted evaluator activation and its dispatch setting.

Acceptance uses the real local 4.77.0 backend for lost acknowledgements, partial
acceptance/missing-only retry, pending native receipts and older-engine index
recovery. Installed Chromium covers the 205-event queue, image/audio/video
decoding, safe Markdown, exact large-payload download, price freezing, evaluator
lifecycle and 390px layout without Node at runtime. Python 3.10/3.13 each pass
848 related installed checks with one optional tokenizers skip. No additional
real model or scientific campaign is part of that acceptance.

## Explicit Gateway and Halo beta profile

Core 0.1.4 adds an opt-in Langfuse 4.80.0 profile, qualified on Linux amd64 with
rootless Podman 3.4.4. The separate `langfuse-ai-images.json` pins the six base
images; Gateway adds its own immutable seventh image. The default remains the
six-service 4.77.0 profile. Changing a release string does not upgrade a profile.

Supply an operator-owned JSON file to `init --ai-profile`:

```json
{
  "schema": "alphacore.langfuse-ai.v1",
  "allowed_hosts": ["models.example.invalid"],
  "private_ips": [],
  "halo": {
    "model": "operator-selected-chat-model",
    "base_url": "https://models.example.invalid/v1",
    "credential_ref": "APP_HALO_KEY"
  },
  "gateway": {
    "port": 19301,
    "service_key_ref": "APP_GATEWAY_SERVICE_KEY",
    "jwt_private_key_ref": "APP_GATEWAY_SIGNING_KEY"
  }
}
```

Replace the example endpoint/model before use. Either `halo` or `gateway` may be
`null`; at least one must be configured. Exact allowed hosts and private IPs have
bounded inventories. HTTP is permitted only for explicitly admitted local IPs;
URLs cannot contain credentials, queries or fragments. Set the three referenced
environment variables through the operator's secret manager before `start`.
The service and signing secrets must differ. The signing key is a P-256 private
PEM; upstream validates the key. Missing credentials fail before Podman mutation
or image downloads. Preparation and status do not resolve model credentials.

```bash
python -m alphacore.services.langfuse --directory ./ai-engine init --ai-profile ./ai-profile.json
python -m alphacore.services.langfuse --directory ./ai-engine start --pull
python -m alphacore.services.langfuse --directory ./ai-engine doctor
```

Gateway is published only on loopback. Its control-plane and Halo's MCP URL use
the owned pod hostname, matching the web listener. Readiness verifies Gateway's
`/ready` and its actual route to the exact web release. It makes no paid model
probe. Status reports `configured_beta`, `ai_model_readiness: not_probed` and
`ai_sandbox: unavailable` separately from service readiness. Halo uses Chat
Completions, one active run per user/organization and worker concurrency one.
The profile supplies no host execution or code sandbox. Enabling the upstream
organization's AI features remains an explicit operator action.

Configure provider connections and personal/service keys in the optional
engine's UI. Model restrictions, expiry and revocation are enforced there; native
Diana connections keep only server credential references. The qualified native
protocol is OpenAI Chat Completions. Responses and Anthropic protocols require
separate qualification. Core retains bounded Gateway response identities on
success, stream, error and cancellation; those headers alone do not prove remote
ingestion. Known provider usage stays with the canonical generation result, and
text responses gain no invented token IDs, logprobs or training provenance.

Stop all seven writers before backup. A normal restore keeps the exact image
lock and data but disables AI execution. To readmit it deliberately, pass
`restore --snapshot ./snapshot --ai-profile ./ai-profile.json`, then provide the
required environment references for an explicit start. Neither restore path
dispatches models. The 4.76-to-4.77 upgrade remains separate; no automatic
4.77-to-4.80 migration is admitted by this beta profile.

Actual acceptance covers personal/service model restrictions, personal-key
revocation, FULL versus USAGE readback, six stream/nonstream tool/error/cancel
cases, seven-service backup/default-off restore/explicit readmission, and Halo
read-only MCP lookup with canonical history. One separately admitted real
Gateway request used 22 input and 2 output tokens without retry; its remote FULL
IO/usage matched the saved native result. See Diana's
[beta acceptance record](https://github.com/tmlr-group/AlphaDiana/blob/main/docs/validation/native-beta-acceptance.md)
for the exact artifact and test inventory. EE, telemetry, SMTP and destructive
retention remain disabled.
