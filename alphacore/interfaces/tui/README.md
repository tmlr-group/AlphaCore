# Alpha terminal workbench

Install the published `alphacore_tui-*.whl` with `python -m pip install /path/to/wheel.whl`.
The wheel uses the Python standard library and starts without any Alpha provider installed.
Build it from source with `python -m build --wheel alphacore/interfaces/tui`.

Connect to the Core browser services using their printed `127.0.0.1` URLs.
Run and Evaluate use the same task and job resources as the browser.

```sh
alpha-tui --apollo-url http://127.0.0.1:8765 \
  --diana-url http://127.0.0.1:8000
```

Use `1`, `2`, `3` to switch views, the arrows to scroll, `R` to refresh and `Q` to quit.

- **Run** uses `O` to open a task, `N` to submit using a registered Apollo project/profile,
  `S` to request a stop and `A` or `D` to decide a pending operation. Review the proposal
  and confirm its exact operation ID. Apollo owns validation, approval and dispatch.
  Supply the same submission key to retry an uncertain submit.
- **Evaluate** uses `O` for a job, `V` for a saved result, `N` to submit a Diana
  `CreateJobRequest` JSON file, `C` to cancel, `U` to resume and `L` to toggle job logs.
  An accepted resume opens the new job ID under the same run ID. Diana owns job eligibility
  and checkpoint recovery. Use the jobs list to check the result of an uncertain submission.
- **Improve** shows the registered Hebe run and its selection history. `S` records a version
  choice with a reason and the current version as a precondition. If a request is uncertain,
  enter the same version and reason again in the same session to retry the original request,
  including its request key and expected version. After a version conflict, refresh and review
  the current selection before making another choice. Hebe owns the ledger and version eligibility.

`--task-id` and `--evaluation-id` select initial detail views. Diana Evaluate connects to a
local-mode evaluation dashboard. Enable live Improve by starting the Apollo workbench with
`--hebe-repository /path/to/ledger --hebe-run RUN_ID`. The path and run are set by the local
workbench operator. A saved history export also works in read-only mode.

```sh
alpha-runs /path/to/ledger history RUN_ID > improvement.json
alpha-tui --improvement-history improvement.json
```

`alpha-workbench-op` in the same wheel exposes the shared resources as JSON for scripts.

```sh
alpha-workbench-op --url http://127.0.0.1:8000 job JOB_ID
alpha-workbench-op --url http://127.0.0.1:8765 events TASK_ID --after 0
alpha-workbench-op --url http://127.0.0.1:8765 history
```
