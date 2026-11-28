# Four-repository upgrade and rollback

Use this procedure when replacing an installed combination. Select an approved
combination with the required scope in the
[compatibility register](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/development/compatibility.md), using the current
manifest linked from [package combinations](../package-combinations.md).
Older register entries remain historical evidence for their exact artifacts;
they are not the default installation recipe. Native platform acceptance remains
separate from main-branch delivery and installed Mac checks.

## Select an immutable combination

Keep the exact Core, Apollo, Diana and Hebe source revisions, all selected wheel
SHA-256 values, dependency resolution and workload profile together. The optional
CLI and GUI are separately built distributions from Core. A source revision for
one of these applications does not identify the foundation wheel automatically.
Development wheels reuse version numbers; a matching version is insufficient.

Copy the approved wheels into a new, task-owned wheelhouse. Preserve the original
wheel files, their checksum manifest and the associated test evidence. Check the
checksums against that independently approved manifest before installation. Do
not generate a new manifest from unknown wheels and call that approval. Do not
select whichever wheel or Git branch happens to be newest.

| Workload | Explicit packages and optional capabilities |
| --- | --- |
| Core mechanisms | `alphacore`; select only the mechanism extras used by the caller |
| Apollo inference API | Core and Apollo; Apollo `api` for OpenAI-compatible generation |
| Diana public data/API | Core and Diana; select data/analysis dependencies for that operation |
| Hebe artifact/history API | Core and Hebe; add the chosen optimizer or training environment separately |
| Operator commands | The relevant backend(s) plus `alphacore-cli`; use CLI `evaluation` for Click-based evaluation commands |
| Apollo workbench | Core, Apollo and `alphacore-gui`; retain explicit registry and state paths |
| Diana dashboard | Core, Diana with `analysis`, and GUI with `evaluation`; use explicit writable results/config paths |
| Local improvement loop | All four backends, the declared optimizer and exact provenance-compatible Diana wheel |

The base packages do not install every model, benchmark, simulator or training
framework. OpenPI, verl, Megatron and external optimization providers retain their
own pinned environments. Do not replace those pins merely to make a combined
Python environment resolve. In particular, the pinned verl profile does not
support Python 3.13; its native training gate uses its supported interpreter.

Read Diana's selected source revision and wheel hash from that combination.
Hebe's packaged pin and trusted file map must approve the actual evaluator bytes;
the combination does not override that independent check. Verified source mode
requires a separate clean checkout at the exact packaged pin. Installing an
arbitrary editable Diana main checkout is intentionally refused. No first-party
Diana submodule is required for the independently installed wheel profile.

## Install beside the existing environment

1. Record the current environment, executable paths, dependency inventory and
   application state locations. Stop only processes owned by the application
   instance being upgraded. Do not terminate an unrelated model or Docker job.
2. Make a consistent backup of owned state using its supported quiescent or
   snapshot procedure. A live SQLite database may have active WAL files; copying
   only the database filename is not a valid general backup procedure.
3. Create a new virtual environment with the interpreter used by the selected
   profile. Leave the previous environment and original state intact.
4. Install each selected Alpha distribution by its exact approved local wheel
   path. Supply all selected Alpha wheels in the same resolver invocation so a
   public index cannot choose a different Alpha package. Resolve ordinary public
   dependencies normally using the recorded constraints.
5. Run the package consistency check and the profile's installed-package checks
   outside all source checkouts. Record import origins and verify every package
   file against wheel RECORD. Also compare actual bytes with the approved source
   manifest; internally consistent RECORD data is not a trust anchor.
6. Start the candidate with copied fixtures and explicit state paths. Verify the
   affected command/API, resource reads, shutdown and reopen behavior before
   directing ordinary work to it.

For example, set `ALPHA_COMBINATION` to the approved manifest and
`ALPHA_WHEELHOUSE` to its verified absolute wheel directory. From a Core checkout
containing the matching validation tool, generate explicit first-party
constraints for the base API profile:

```sh
python3 -m venv .venv-alpha-candidate
python3 scripts/package_combination.py export "$ALPHA_COMBINATION" \
  --wheelhouse "$ALPHA_WHEELHOUSE" \
  --packages alphacore,alphaapollo,alphadiana,alphahebe \
  --output base-api-first-party.txt
.venv-alpha-candidate/bin/python -m pip install \
  -c base-api-first-party.txt alphacore alphaapollo alphadiana alphahebe
.venv-alpha-candidate/bin/python -m pip check
```

Select CLI/GUI in the export and add their packages and required extras to the
installation command when choosing an interaction profile. Regenerate exported
constraints after relocating the wheelhouse; keep previous output files as
receipts. This example installs the base APIs; it
does not provision a real model, optimizer or complete evaluation environment.
Use the actual frozen dependency inventory for a repeat of recorded acceptance.

Apollo's installation guide, Diana's `ALPHADIANA_WHEELHOUSE` source installer and
Hebe's installation guide describe their respective operator profiles. Installing
the library API does not promise that legacy CLI forwards can run without the
separate interaction package. A missing optional provider must remain an
actionable failure, not trigger a silent dependency download or model fallback.

## State and compatibility checks

| State or interface | Required upgrade behavior |
| --- | --- |
| Apollo conversation/history | Historical records remain readable where their reader supports them; readability does not authorize automatic execution resume |
| Apollo workflow/model identity | Record every effective executing component; changed source/resource identity requires the applicable explicit rebind or a new run |
| Hebe CAS/history/journals | Keep original content addresses, selection history and operation receipts; never repair missing evidence by redispatching an uncertain side effect |
| Hebe verified Diana runtime | Match the trusted source/wheel manifest and its mode; a same-version wheel or an editable sibling path is not an equivalent origin |
| Diana results and scoring | Preserve protocol identifiers, private/public boundaries, scorer identity and original failed/unscoreable outcomes; do not reinterpret saved grades under another protocol silently |
| CLI/GUI | Use the versioned provider APIs; help may work without a backend, while actual operations require its compatible installed provider |
| Training checkpoints and robot identities | Preserve architecture/tokenizer/adapter/reset/codec contracts; a renamed module does not authorize a different checkpoint or native runtime |
| Application memory | Preserve owner and scope; backend relocation grants no access to another application's memory or protected reference data |

Validate package ownership, required resource reads and actual consumer calls
for the selected combination. Consult its qualification record for the tested
installation orders, interpreters and profiles. Earlier extraction checks do
not establish acceptance of a later artifact set. Keep model, browser, isolation
and native-platform evidence scoped to their recorded workloads.

## Roll back a combination

Stop and reap only the candidate instance's owned workers. Select the previous
recorded complete environment and its matching state snapshot, then run its
minimal startup, reader and consumer checks before resuming work. Keep failed
candidate evidence for diagnosis. Never downgrade a journal, checkpoint or
database in place by deleting fields or rewriting identity hashes.

Roll back providers and consumers together. Reverting Core alone can leave new
Apollo/Diana/Hebe imports unresolved; reinstalling an old Apollo distribution can
restore the historical duplicate Hebe namespace. Do not overlay that distribution
on a new environment. The initial source baseline is recorded in the execution
plan, but it was not a fully validated four-repository combination. The limited
P1 register entry is not a general rollback target for later features.

Git rollback and runtime-data rollback are separate decisions. Preserve original
user state. New state without a verified old reader remains archived or read-only
until an explicit compatible migration is available. No automated downgrade or
replay is implied by this guide.

## Landing and remaining platform gates

Publish the provider commit before consumers refer to it. Keep a single canonical
compatibility entry describing the exact code tested; the later documentation
commit need not refer to itself. Integrate through each repository's actual
review/server requirements and verify the resulting main SHA with affected
installed consumer checks. Four main branches cannot change atomically.

Mac CPU/Metal inference and a tested Docker alternative do not establish native
Linux isolation, rootless Podman, CUDA/distributed training, official scientific
assets or real robotics simulation support. Keep those M3 gates visible with
their required host and workload. A bounded local-model tie is a valid observed
outcome, not a demonstrated quality improvement.
