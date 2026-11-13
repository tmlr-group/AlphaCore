# Alpha terminal workbench

Build `alphacore-tui` from `apps/tui`. It uses the Python standard library and
can open without any Alpha providers installed. To connect the Run and Evaluate
views, start the corresponding Core browser service in its own environment and
use the exact `127.0.0.1` URL. The terminal uses the same HTTP task status and
events as the browser.

```sh
alpha-tui --apollo-url http://127.0.0.1:8765 \
  --diana-url http://127.0.0.1:8000
```

Use `1`, `2`, `3` to switch views, the arrows to scroll, `R` to refresh, and `Q`
to quit. In Run, `O` opens a task by ID, `N` submits through a registered Apollo
project/profile, and `S` requests a stop. Apollo handles validation, ownership
and idempotency. Supply the same submission key to retry an uncertain submit.
Tool approvals continue through the Apollo workbench. `--task-id` and
`--evaluation-id` select initial detail views.

Improve displays an exported public run history. The ledger is opened by the
existing CLI, and the TUI reads only the JSON file you select. Refresh to read a
new export.

```sh
alpha-runs /path/to/ledger history RUN_ID > improvement.json
alpha-tui --improvement-history improvement.json
```
