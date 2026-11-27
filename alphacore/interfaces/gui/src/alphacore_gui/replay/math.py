"""Math presentation for the saved execution workbench."""

from __future__ import annotations

import json

from .page import DOMAIN_INDEX, _domain_workflow, _metric_stat, _run_sidebar, esc
from .state import math_href


def math_run_sidebar(views: list[dict], current: dict) -> str:
    """MATH owns its task replays and URL-backed selection."""

    items = "".join(
        f'<a class="{"on" if view["task_slug"] == current["task_slug"] else ""}" '
        f'href="{esc(math_href(view["task_slug"]))}"><span>{esc(view["display"]["title"])}</span>'
        f"<span class=mono>{len(view['steps'])} rounds · up to "
        f"{view['representative_case']['scale']:,} {esc(view['display']['scale_noun'])}</span></a>"
        for view in views
    )
    return _run_sidebar(
        domain="MATH", title=f"Recorded optimization tasks · {len(views)}", items=items
    )


def math_task_summary(view: dict | None) -> str:
    if view is None:
        return ""
    display = view["display"]
    application = display["application"]
    if view["task_type"] == "knot":
        facts = (
            ("mathematical model", display["technical_name"]),
            ("public demo case", view.get("public_demo_case_count") or len(view["replay_cases"])),
            ("success target", application["success"]),
            ("acceptance owner", "Trusted Regina replay"),
        )
    else:
        facts = (
            ("mathematical model", display["technical_name"]),
            ("largest problem", view["representative_case"]["label"]),
            ("success target", application["success"]),
            ("measured cases", view["evaluation_case_count"]),
        )
    fact_cards = "".join(
        f"<div class=task-fact><span>{esc(label)}</span><b>{esc(value)}</b></div>"
        for label, value in facts
    )
    return f"""<section class="domain-task math-application" data-section=task>
<div class=domain-heading><div><span class=index>{DOMAIN_INDEX["math"]} · MATH</span>
  <h2>{esc(display["heading"])}</h2><p>{esc(display["intro"])}</p></div>
  <span class="source-chip ready">ALPHAAPOLLO MATH DEMO</span></div>
<div class=math-application-grid>
  <article class=task-brief><span class=kicker>
    REAL-WORLD MISSION · {esc(application["sector"])}</span>
    <h3>{esc(application["mission"])}</h3><p>{esc(application["story"])}</p></article>
  <article class=math-impact><span>WHY ITERATION MATTERS</span>
    <p>{esc(application["impact"])}</p></article>
</div>
<div class="task-facts math-application-facts">{fact_cards}</div>
</section>"""


def math_workflow(view: dict | None) -> str:
    if view is None:
        return ""
    display = view["display"]
    improved = sum(step["status"] == "improved" for step in view["steps"])
    if view["task_type"] == "cgal":
        proposal_node = (
            "Call the CGAL tool",
            "The solver records bounded controls; a successful tool call produces one "
            "complete candidate mesh for that round.",
        )
        evaluation_node = (
            "Measure independently",
            "The protected reference is used only by the trusted Verifier to recompute "
            "surface and feature metrics.",
        )
    elif view["task_type"] == "knot":
        proposal_node = (
            "Use Regina tools",
            "The model submits a bounded state-local certificate; the adapter records "
            "the tool evidence and the Verifier owns acceptance.",
        )
        evaluation_node = (
            "Replay public demo",
            f"{display['evaluation']} is measured on the recorded public demo case; "
            "no held-out split is claimed.",
        )
    else:
        proposal_node = (
            "Propose algorithm",
            "The solver records a concrete algorithm and code change for each of "
            f"{len(view['steps'])} rounds.",
        )
        evaluation_node = (
            "Evaluate held-out",
            f"{display['evaluation']} is measured across "
            f"{view['evaluation_case_count'] or 'the recorded'} evaluation cases.",
        )
    return _domain_workflow(
        title="Propose → validate → evaluate → retain or revise",
        copy=display["workflow"],
        badge=f"{len(view['steps'])}× EVOLUTION LOOP",
        nodes=(
            proposal_node,
            (
                "Validate contract",
                f"{display['validation']} are checked before a result can be scored.",
            ),
            evaluation_node,
            ("Retain best", f"{improved} proposals improved the accepted best-so-far solution."),
            (
                "Revise from feedback",
                "Candidate and best curves remain visible for the next iteration.",
            ),
        ),
    )


def _math_score(value: object) -> str:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return "—"
    number = float(value)
    return f"{number:,.0f}" if abs(number) >= 1_000 else f"{number:.3f}"


def math_evolution(math_view: dict | None) -> str:
    """Render every Math proposal beside the score recorded for that step."""

    if math_view is None:
        return (
            "<div class=domain-heading><div><span class=index>03 · MATH</span>"
            "<h2>Proposal-by-proposal optimization</h2></div>"
            '<span class="source-chip pending">REPLAY NOT ATTACHED</span></div>'
            "<div class=math-empty>Pass <code>--math-data /path/to/run-data.js</code> "
            "to inspect the recorded AlphaApollo-Math iterations here.</div>"
        )

    return math_loop_summary(math_view) + math_replay(math_view) + math_step_details(math_view)


def math_loop_summary(math_view: dict) -> str:
    """Run identity and telemetry for the shared overview block."""

    representative = math_view["representative_case"]
    case_label = representative["label"]
    display = math_view["display"]
    identity_copy = display.get(
        "identity_copy",
        "AlphaApollo revises one general solution, then the Verifier measures every round.",
    )
    improved = sum(step["status"] == "improved" for step in math_view["steps"])
    if math_view["task_type"] == "knot":
        best = math_view["replay_cases"][-1]["benchmark"]["best_score"]
        kpis = (
            ("model rounds", math_view["agent_invocations"]),
            ("new best rounds", improved),
            ("agent tool runs", math_view.get("executed_tool_calls")),
            ("tool attempts", math_view.get("tool_call_attempts")),
            ("policy refusals", math_view.get("refused_tool_calls")),
            ("retained crossings", best),
        )
        identity = (
            "AlphaApollo explores with Regina; the trusted Verifier independently "
            "replays each submitted certificate."
        )
    else:
        kpis = (
            ("evolution rounds", math_view["agent_invocations"]),
            ("measured cases", math_view["evaluation_case_count"]),
            ("new best rounds", improved),
            ("largest problem", case_label),
            ("reference baseline", display["baseline"]["name"]),
            ("primary score", display["score_label"]),
        )
        identity = (
            "AlphaApollo revises one general solution, then the Verifier measures every round."
        )
    kpi_cards = "".join(
        f"<div><span>{esc(label)}</span><b>{esc(value if value is not None else '—')}</b></div>"
        for label, value in kpis
    )
    return f"""<div class=math-run-head>
  <article class=math-identity><span class=hero-kicker>RECORDED ALPHAAPOLLO EVOLUTION</span>
    <h3>{esc(display["title"])}</h3>
    <p>{esc(identity_copy if math_view["task_type"] != "knot" else identity)}</p></article>
  <div class=math-kpis>{kpi_cards}</div>
</div>"""


def math_replay(math_view: dict) -> str:
    """Animated geometry synchronized with the current LLM proposal."""

    return _math_replay(math_view)


def math_step_details(math_view: dict) -> str:
    """Every recorded proposal and its measured statistics."""

    last_index = len(math_view["steps"]) - 1
    steps = "".join(
        _math_step(
            step,
            expanded=index in (0, last_index),
            task_type=math_view["task_type"],
        )
        for index, step in enumerate(math_view["steps"])
    )
    return f"<div class=math-steps>{steps}</div>"


def _math_replay(math_view: dict) -> str:
    cases = math_view["replay_cases"]
    case_buttons = "".join(
        f'<button type=button class="{"active" if index == len(cases) - 1 else ""}" '
        f'data-math-case="{esc(case["id"])}">{esc(case["label"])}</button>'
        for index, case in enumerate(cases)
    )
    display = math_view["display"]
    payload = json.dumps(
        {
            "task_type": math_view["task_type"],
            "display": display,
            "cases": cases,
            "steps": math_view["steps"],
        },
        separators=(",", ":"),
    ).replace("<", "\\u003c")
    metric_slots = "".join(
        f"<div><span data-math-field=metric{index}Label>—</span>"
        f"<b data-math-field=metric{index}>—</b></div>"
        for index in range(4)
    )
    task_type = esc(math_view["task_type"])
    visual_title = esc(display["visual_title"])
    visual_hint = esc(display["visual_hint"])
    visual_heading = esc(display["heading"])
    visual_footer = esc(display["visual_footer"])
    score_label = esc(display["score_label"])
    score_direction = esc(f"{display.get('score_direction', 'lower')} is better")
    trajectory_label = esc(display.get("trajectory_label", "LLM OUTPUT TRAJECTORY"))
    baseline = display["baseline"]
    benchmark = cases[-1]["benchmark"]
    improvement = benchmark["improvement_percent"]
    improvement_display = "—" if improvement is None else f"{improvement:.2f}%"
    return f"""<section class=math-live data-math-replay data-math-task={task_type}>
  <div class=math-live-controls><div class=math-case-switch>{case_buttons}</div>
    <div class=math-play-controls><button type=button data-math-previous
      aria-label="Previous replay round">←</button>
      <button type=button data-math-play aria-label="Play replay rounds">▶ PLAY</button>
      <button type=button data-math-next aria-label="Next replay round">→</button>
      <button type=button data-math-reset aria-label="Reset replay view">
        RESET VIEW</button></div></div>
  <section class=math-benchmark aria-label="Baseline comparison">
    <header><span>BASELINE COMPARISON ·
      <b data-math-field=benchmarkCase>{esc(cases[-1]["label"])}</b></span>
      <strong data-math-field=benchmarkStatus data-state={esc(benchmark["state"])}>
        {esc(benchmark["status"])}</strong></header>
    <div class=math-benchmark-grid>
      <article><span>REFERENCE BASELINE</span>
        <b data-math-field=baselineName>{esc(baseline["name"])}</b>
        <strong data-math-field=baselineScore>
          {esc(_math_score(benchmark["baseline_score"]))}</strong>
        <small data-math-field=baselineOrigin>{esc(benchmark["baseline_origin"])}</small></article>
      <i aria-hidden=true>→</i>
      <article><span>ALPHAAPOLLO BEST</span><b>{score_label}</b>
        <strong data-math-field=bestBenchmarkScore>
          {esc(_math_score(benchmark["best_score"]))}</strong>
        <small>best retained solution</small></article>
      <i aria-hidden=true>→</i>
      <article><span>IMPROVEMENT</span><b>versus baseline</b>
        <strong data-math-field=baselineImprovement>{esc(improvement_display)}</strong>
        <small>{score_direction}</small></article>
    </div>
    <footer><p>{esc(baseline["note"])}</p>
      <b data-math-field=benchmarkDetail>{esc(benchmark["detail"])}</b></footer>
  </section>
  <div class=math-live-grid><article class=math-canvas-panel>
    <header class=math-canvas-head><b>{visual_title}</b>
      <span data-math-field=hint>{visual_hint}</span></header>
    <div class=math-canvas-wrap>
      <canvas tabindex=0 aria-label="Animated {visual_heading} replay. Use arrow keys to pan,
        plus or minus to zoom, and zero to reset."></canvas>
      <div class=math-canvas-overlay><span data-math-field=context>—</span>
        <span data-math-field=zoom>1.0×</span></div></div>
    <footer class=math-canvas-footer><span>{visual_footer}</span>
      <span data-math-field=animation>REAL VERIFIER OUTPUT</span></footer>
  </article><aside class=math-live-stats>
    <div class=math-round-readout><div><strong data-math-field=round>START</strong>
      <span> / <b data-math-field=total>10</b> ROUNDS</span></div>
      <span class=math-live-status data-math-field=status>NO SOLUTION</span></div>
    <div class=math-primary-score><span data-math-field=scoreLabel>{score_label}</span>
      <strong data-math-field=score>—</strong>
      <b><span data-math-field=improvement>—</span> versus baseline ·
      <span data-math-field=best>—</span> best score</b></div>
    <div class=math-live-metrics>{metric_slots}</div>
    <div class=math-curve-head><span><i class=candidate></i>Candidate
      <i class=best></i>Best so far <i class=baseline></i>Baseline</span>
      <b>{score_label} · {score_direction.upper()}</b></div>
    <svg data-math-curve viewBox="0 0 420 150" role=img
      aria-label="Candidate and best score by round"></svg>
    <article class=math-llm-output><span>{trajectory_label}</span>
      <b data-math-field=algorithm>Seed baseline</b>
      <p data-math-field=proposal>No proposal recorded for the seed solution.</p></article>
  </aside></div>
  <div class=math-timeline data-math-timeline aria-label="Replay round timeline"></div>
  <input class=math-slider data-math-slider type=range min=0 value=0
    aria-label="Choose AlphaApollo Math round">
</section>
<script id=math-replay-data type=application/json>{payload}</script>
<script src="/ui-assets/math_replay.js"></script>"""


def _math_step(step: dict, *, expanded: bool, task_type: str) -> str:
    status = str(step["status"])
    valid = step["valid"] is True
    stat_items = [
        _metric_stat("candidate score", step["candidate_score"]),
        _metric_stat("best score", step["best_score"], good=True),
        _metric_stat("round improvement", step["candidate_improvement"], suffix="%", good=True),
        _metric_stat("best improvement", step["best_improvement"], suffix="%", good=True),
        _metric_stat("agent time", step["agent_seconds"], suffix="s"),
        _metric_stat("evaluation time", step["evaluation_seconds"], suffix="s"),
    ]
    if step.get("tool_call_attempts") is not None:
        stat_items.extend(
            (
                _metric_stat("tool attempts", step["tool_call_attempts"]),
                _metric_stat("tool executed", step["executed_tool_calls"], good=True),
                _metric_stat("policy refusals", step["refused_tool_calls"]),
            )
        )
        if step.get("failed_tool_calls"):
            stat_items.append(_metric_stat("failed executions", step["failed_tool_calls"]))
        if step.get("unmatched_tool_calls"):
            stat_items.append(_metric_stat("unmatched evidence", step["unmatched_tool_calls"]))
    stats = "".join(stat_items)
    open_attribute = " open" if expanded else ""
    status_class = "improved" if status == "improved" else ("valid" if valid else "")
    detail = "valid submission" if valid else "validation failed"
    changed = step.get("candidate_changed") if task_type == "knot" else step.get("code_changed")
    if changed is False:
        detail += " · no candidate change" if task_type == "knot" else " · no code change"
    audit = _math_knot_audit(step) if task_type == "knot" else ""
    return f"""<details class=math-step id="math-step-{step["iteration"]}"{open_attribute}>
  <summary><span class=math-step-index>R{step["iteration"]:02d}</span>
    <span class=math-step-title><b>{esc(step["algorithm"])}</b><span>{esc(detail)}</span></span>
    <span class="math-step-status {status_class}">{esc(status)}</span></summary>
  <div class=math-step-body><article class=proposal-copy><h4>DETAILED PROPOSAL</h4>
    <p>{esc(step["summary"])}</p></article><div class=math-stats>{stats}</div></div>{audit}
</details>"""


def _math_knot_audit(step: dict) -> str:
    raw_moves = step.get("certificate_moves")
    moves = raw_moves if isinstance(raw_moves, list) else []
    if moves:
        move_items = "".join(_math_knot_move(move, index) for index, move in enumerate(moves, 1))
    else:
        move_items = "<li class=empty>No replayable certificate reached the Verifier.</li>"

    status = str(step.get("status", "unknown"))
    decision = {
        "improved": "VALID · RETAINED AS NEW BEST",
        "matched-best": "VALID · BEST UNCHANGED",
        "regressed": "VALID · ROLLED BACK TO PRIOR BEST",
        "invalid": "REJECTED · PRIOR BEST RETAINED",
    }.get(status, status.upper())
    decision_class = "" if step.get("valid") is True else " rejected"
    feedback = step.get("verifier_feedback") or step.get("verifier_error")
    feedback = feedback or "No Verifier feedback was recorded for this round."
    move_limit = step.get("max_certificate_length")
    peak = step.get("peak_crossing_count")
    temporary = step.get("max_temporary_crossing_increase")
    version = step.get("regina_version") or "not invoked"
    submitted = step.get("submitted_certificate_steps")
    matched = step.get("matched_certificate_steps")
    trace_matched = step.get("certificate_tool_trace_matched")
    if trace_matched is None:
        tool_trace = "not submitted"
    elif trace_matched:
        tool_trace = f"{matched} / {submitted} matched"
    else:
        tool_trace = f"{matched} / {submitted} mismatch"
    move_limit_display = move_limit if move_limit is not None else "—"
    peak_display = peak if peak is not None else "—"
    temporary_display = temporary if temporary is not None else "—"
    return f"""<section class=math-knot-audit aria-label="Trusted certificate audit">
  <div><h4>AGENT-SUBMITTED CERTIFICATE · TRUSTED REPLAY</h4>
    <ol class=math-knot-moves>{move_items}</ol></div>
  <div class=math-knot-decision><b class="{decision_class.strip()}">{esc(decision)}</b>
    <div class=math-knot-bounds>
      <span>CERTIFICATE<strong>{len(moves)} / {esc(move_limit_display)} moves</strong></span>
      <span>PEAK STATE<strong>{esc(peak_display)} crossings</strong></span>
      <span>TEMPORARY LIMIT<strong>+{esc(temporary_display)} crossings</strong></span>
      <span>TRUSTED ENGINE<strong>Regina {esc(version)}</strong></span>
      <span>AGENT TOOL TRACE<strong>{esc(tool_trace)}</strong></span>
    </div>
    <details class=math-knot-feedback><summary>EXACT VERIFIER FEEDBACK</summary>
      <p>{esc(feedback)}</p></details></div>
</section>"""


def _math_knot_move(move: object, index: int) -> str:
    if not isinstance(move, dict):
        return f"<li class=empty>{index:02d} · malformed move evidence</li>"
    operation = move.get("operation", "UNKNOWN")
    locator_order = (
        "crossing_index",
        "arc_id",
        "upper_arc_id",
        "upper_side",
        "lower_arc_id",
        "lower_side",
        "side",
        "sign",
    )
    locator = " · ".join(f"{name}={move[name]}" for name in locator_order if name in move)
    suffix = f"<span>{esc(locator)}</span>" if locator else ""
    return f"<li><span>{index:02d}</span><code>{esc(operation)}</code>{suffix}</li>"
