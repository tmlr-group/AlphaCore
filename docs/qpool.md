# qpool: pool status and GPU requests

`qpool` lets every local user of a host that runs an `alphacore-serving` gateway
see the shared pool and ask it for GPUs on that host. It needs no API key: viewing
uses the gateway's unauthenticated `GET /pool/status`, and the kernel identifies
whoever asks for GPUs.

The first half of this page is for users. The second half covers what an
operator configures so that `qpool` works. The configuration reference stays in
the [serving guide](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/alphacore/serving/README.md#run-a-shared-pool-as-a-service).

GPU sampling and process attribution require a Linux host with `nvidia-smi`;
local GPU requests use Linux `SO_PEERCRED`. The status-view client only needs
Python and access to the gateway. Install the separate `alphacore-serving`
distribution for its console script.

## For users

### See the pool

```bash
qpool                 # pool summary, users and GPUs
qpool pool            # summary, users and every replica
qpool gpu             # every host's GPUs
qpool gpu node-b      # one host's GPUs
qpool gpu --watch     # refresh every 2 s (--watch 5 for every 5 s; Ctrl-C stops)
qpool --json          # the raw report, for scripts
qpool help            # a guide with examples; qpool help request: one command
```

In a terminal, `qpool` colors states and draws utilization and memory bars; set
`NO_COLOR=1` or pipe the output for plain text.

Example (host and user names are illustrative):

```text
Pool status via node-a at 2026-11-18 11:40:02

Replicas: 4 ready, 1 draining
Requests: 9 running and 0 waiting in engines, 0 queued in gateways

Last 24 h: 4210 requests, 12 failed (0.3%)

USER   IN FLIGHT  QUEUED  24H REQUESTS  24H FAILED
alice          7       0          3650          10
bob            2       0           560           2
TOTAL          9       0          4210          12

GPU       UTIL  AVG10S  MEMORY      FREE   USE
── node-a ──────────────────────────────────────────────────────────────
node-a:0  100%    100%  73.4/80.0G  6.6G   pool node-a-gpu0 (fixed, ready)
node-a:1    0%      0%  0.0/80.0G   80.0G  idle; the pool may start a replica here in 12 min
node-a:2  100%     97%  73.9/80.0G  6.1G   pool node-a-auto-01 (auto, ready)
...
node-a:6   98%     91%  30.1/80.0G  49.9G  reserved: data prep (ops, 11-17 18:39)
                                           users: carol 30.0G
node-a:7    0%      0%  0.0/80.0G   80.0G  held for dave (8 min left): eval sweep
── node-b ──────────────────────────────────────────────────────────────
...
```

What the pool part shows:

- **Replicas** counts model replicas by state: `ready` takes requests, `draining`
  takes no new requests and finishes the ones it has, and `loading` is an engine
  that is running on its GPUs but has not been admitted yet.
- **Requests** adds up the engines' own running and waiting requests, and the
  requests the gateways hold in their per-user queues.
- **USER** lists each API tenant's requests that are in flight or queued, added up
  over every gateway in the pool. `24H REQUESTS` and `24H FAILED` count each
  tenant's generation requests over the last day; a failure is an error status or
  a stream cut short, while a client that disconnects is not one. The
  `Last 24 h` line adds them up for the whole pool.
- **REPLICA** (in `qpool pool` only) lists each replica's host, GPUs, state and
  engine load. A draining replica shows the operator's note: reason, who set it
  and since when. The GPU part names the same replicas per GPU.

What the GPU part shows, per GPU: utilization now (`UTIL`) and averaged over the
last 10 s (`AVG10S`), memory in use, free memory, and in `USE` what the GPU is for:

| `USE` says | Meaning |
| --- | --- |
| `pool NAME (fixed\|auto, STATE)` | A pool replica runs here. `fixed` replicas are configured by hand; `auto` replicas were started by the pool on idle GPUs. |
| `draining: REASON (BY, SINCE)` | The replica on this GPU is being drained, for example to free the GPU. |
| `reserved: REASON (BY, SINCE)` | An operator took this GPU out of the pool. The pool never starts a replica here. |
| `held for USER (N min left): REASON` | The GPU was granted to `USER` through `qpool request`. `starts when freed` means the GPU is still being freed. |
| `users: NAME MEM, ...` | Processes outside the pool, by Linux user and memory. `also used by:` marks them on a GPU that also runs a replica. |
| `idle; the pool may start a replica here in N min` | Nobody uses the GPU. If it stays idle, the pool may start a replica on it. |
| `idle` | Nobody uses the GPU, and the pool does not plan to use it. |

A host the gateway cannot reach is marked `unreachable`, and its last report is
shown with its age.

### Ask for GPUs

Run these on the host where you want the GPUs:

```bash
qpool request 2 --reason "eval sweep for paper X"     # two GPUs on this host
qpool request 1 --reason "debug run" --min 20         # hold it for 20 minutes once free
qpool mine                                            # your request on this host
qpool release                                         # give back all GPUs held for you
qpool release 6 7                                     # give back GPUs 6 and 7 only
```

- `--reason` is required, at most 200 characters, and shown to everyone in
  `qpool gpu`.
- The pool frees the GPUs you asked for, if the operator's policy allows it, and
  holds each one for you. A held GPU's timer (`--min`, the default and the
  maximum are set by the operator, usually 10 and 30 minutes) starts once the GPU
  is free. Start your job on it before the timer runs out. The pool never starts
  a replica on a GPU while it is held for you.
- `qpool request` waits while other users' requests on the same host are handled,
  one at a time. When a replica must drain first, the GPU shows `starts when freed`
  until it is free. The command prints the outcome and which GPUs are yours.
- The operator's policy decides the rest: which GPUs you get, whether a request
  is all or nothing, how many open requests you may have, and when a hold ends.
  A common policy ends the hold as soon as your process appears on the GPU. The
  GPU then stays yours for as long as your process uses it.
- Every message comes from the pool. The exit status is 0 when the pool's answer
  says `ok`, and 1 otherwise. `--json` prints the full answer.

### Example: a GPU's round trip

This walk-through assumes a common setup: a replica uses one GPU, a hold lasts
10 minutes, and the pool starts a replica on a GPU that has been idle for 10
minutes. Your operator may use other values; `qpool gpu` shows what applies.

1. **Ask.** At 13:00 you run `qpool request 1 --reason "debug run"`. The pool
   gives you an idle GPU, or drains a replica the pool started by itself. It
   never takes a replica an operator configured by hand. `qpool gpu` shows the
   GPU as `held for alice (starts when freed): debug run` while the replica
   finishes its open requests.
2. **Start within the hold.** Once the GPU is free, the 10-minute hold starts:
   `held for alice (10 min left): debug run`. Start your job before it runs out. As soon as
   your process appears on the GPU, the hold ends and the GPU is yours for as long
   as your process uses it. There is no time limit.
3. **Finish.** At 14:00 your job exits. You do not need `qpool release`: the
   pool checks every GPU every 30 seconds. A GPU is idle when it has no compute
   process and uses less than 1 GiB of memory. `qpool gpu` then shows
   `idle; the pool may start a replica here in 10 min`.
4. **The pool takes it back.** At about 14:10, after 10 idle minutes, the pool
   starts a replica on the GPU. It loads for a few minutes and then takes
   requests again.

Things that change this timeline:

- **A leftover process keeps the GPU.** A Jupyter kernel, a debugger or an orphaned
  worker that still holds a CUDA context counts as a compute process, so the GPU
  never becomes idle. Exit them when you are done.
- **Replicas that span two GPUs need two idle GPUs.** Where a replica uses a pair,
  the pool starts one as soon as any two GPUs are idle, preferring two behind the
  same PCIe switch. A single idle GPU waits until another one frees up.
- **An unused hold.** If you never start a job, the hold expires after its
  minutes and the 10-minute idle window starts then. `qpool release` ends the
  hold at once, so the GPU returns 10 minutes after you release it.
- **Reserved GPUs stay out.** A GPU shown as `reserved:` was taken out by an
  operator. The pool never starts a replica there until the operator returns it.

### Messages

| Message | What to do |
| --- | --- |
| `qpool: cannot read http://127.0.0.1:19400/pool/status` | No gateway on this host or port. Set `QPOOL_URL` or ask the operator. |
| `this gateway does not take GPU requests` | Viewing works, but this host does not accept requests. |
| `invalid request: ...` | Fix the argument the message names (GPU count, minutes or reason). |
| `the pool is busy with other requests; try again` | Another user's request held this host for longer than the action timeout. |
| `the pool did not answer in time` / `could not handle this` | The operator's command failed. Ask the operator. |

### Without the command

`qpool` reads `http://127.0.0.1:19400` by default; `--url URL` or `QPOOL_URL`
changes it. The same tables are available over HTTP:

```bash
curl -s '127.0.0.1:19400/pool/status?format=text'
curl -s '127.0.0.1:19400/pool/status?format=text&section=gpu&host=node-b'
curl -s '127.0.0.1:19400/pool/status'               # JSON for the whole pool
curl -s '127.0.0.1:19400/pool/status?scope=local'   # JSON for this host only
```

`section` is `all` (default), `pool` or `gpu`. GPU requests are available only
through `qpool`, because the gateway must learn the caller's login from the
local Unix socket.

## For operators

### Enable the status view

Add a `status` section to each gateway's service configuration. `hosts` lists every
gateway in display order; the entry without `url` is this gateway:

```json
"status": {
  "name": "node-a",
  "hosts": [{"name": "node-a"}, {"name": "node-b", "url": "http://127.0.0.1:19491"}],
  "interval_seconds": 2,
  "window_seconds": 10,
  "peer_seconds": 3,
  "usage_dir": "/var/lib/pool/usage"
}
```

- Each gateway samples only its own GPUs with `nvidia-smi` and attributes every
  compute process to its Linux user. A process belongs to a replica when it, or
  one of its ancestors, was started with `--port N` for a configured replica port.
  `vllm serve` and its workers match this rule.
- A gateway asked for the whole pool fetches each peer's `?scope=local` report
  within `peer_seconds`. It sends no upstream key to peers. Reach a peer on
  another host through the same kind of loopback tunnel used for its engines.
- Every gateway counts its tenants' generation requests and failures in 10-minute
  buckets for the last day. With `usage_dir`, each gateway process saves its
  counts there every minute and at exit, so a handover keeps them; without it,
  counts start again with each process. `/tokenize` is not counted.
- The report names tenants and GPU users. Keep the gateway on loopback or a
  trusted address.
- Notes shown to users come from the configuration, and a reload applies them
  without a restart:
  - `"reservations": {"7": {"reason": "...", "by": "...", "since": "<ISO time>"}}`
    explains a GPU listed in `autoscale.exclude_gpus`.
  - A `replicas` entry's `"draining"` accepts the same note object in place of
    `true`.

### Enable GPU requests

Add an `actions` section:

```json
"actions": {
  "socket": "/shared/run/qpool.sock",
  "command": ["/opt/pool/bin/pool-tool", "_user"],
  "default_minutes": 10,
  "max_minutes": 30,
  "max_gpus": 8,
  "timeout_seconds": 120
}
```

The gateway listens on the socket with mode 0666, so every directory above it
must be searchable by every user. For each connection it:

1. reads the caller's login from the kernel (`SO_PEERCRED`); the caller cannot
   name another user;
2. validates the message: `request` needs `1 <= count <= max_gpus`,
   `1 <= minutes <= max_minutes` and a reason; `release` takes a list of GPU
   indices; `mine` takes nothing;
3. runs `command + [action, user]` as the gateway's own user, with the validated
   message as one JSON line on stdin, one action at a time per gateway, within
   `timeout_seconds`;
4. returns the command's stdout to the caller. It must be one JSON object;
   `qpool` prints its `lines` and uses `ok` as the exit status.

```text
$ echo '{"action": "request", "count": 2, "minutes": 10, "reason": "eval"}' \
    | /opt/pool/bin/pool-tool _user request alice
{"ok": true, "lines": ["GPUs 6, 7 on node-a are being freed for you ..."]}
```

The command owns the policy and the side effects. The package defines only the
contract. To make the pool respect a grant, the command writes `holds` to the
service configuration:

```json
"holds": {"6": {"user": "alice", "reason": "eval", "until": "2026-11-18T12:10:00+08:00"}}
```

- A hold without `until` lasts until the command sets one, for example while
  a replica on that GPU is still draining. `qpool gpu` then shows
  `starts when freed`.
- The scaler treats a held GPU as busy, so its idle window starts only when the
  hold ends. `/pool/status` shows the holder, the reason and the remaining time.
- Remove a hold when it ends. A hold whose `until` has passed no longer blocks
  the scaler.

A policy that has worked well in practice:

- Take idle GPUs first. Then drain `auto` replicas, never `fixed` ones, and
  always keep at least one replica on the host.
- Grant all or nothing, and allow one open request per user.
- Start the timer when the GPU is free. End the hold when the timer runs out,
  when the user's process appears on the GPU, or on `qpool release`.
- Have every tool that launches replicas take the same lock as the command, and
  have it refuse held and reserved GPUs.

### Install `qpool` for every user

`qpool` is a console script of `alphacore-serving`. `alphacore_serving/qpool.py`
uses only the standard library, so it also runs on its own with Python 3.10 or
newer. Put it on every user's `PATH` once per host, as root:

```bash
install -m 0755 alphacore/serving/src/alphacore_serving/qpool.py /opt/pool/bin/qpool
ln -sf /opt/pool/bin/qpool /usr/local/bin/qpool
```

Every login then runs `qpool` directly. With a symlink, an upgrade only replaces
the target file. Updating a root-owned target requires root; an operator can
update it without root only if explicitly granted ownership or write access.
Keep the target writable only by the operator,
because every user runs it. Set `QPOOL_URL` in `/etc/environment` when the
gateway does not listen on `127.0.0.1:19400`.
