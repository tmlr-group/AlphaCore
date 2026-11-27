"""Vla presentation for the saved execution workbench."""

from __future__ import annotations

import json

from .page import (
    DOMAIN_INDEX,
    _domain_task_summary,
    _domain_workflow,
    _metric_stat,
    _run_sidebar,
    esc,
)
from .state import vla_href


def vla_run_sidebar(view: dict) -> str:
    """VLA owns its recorded case/run groups; BIO runs never appear here."""

    items = "".join(
        f'<a class="{"on" if case["id"] == view["case_id"] else ""}" '
        f'href="{esc(vla_href(case["id"]))}"><span>{esc(case["id"])} · '
        f"{esc(case['title'])}</span><span>{esc(case['task_instruction'])}</span></a>"
        for case in view["cases"]
    )
    return _run_sidebar(domain="VLA", title=f"Recorded cases · {len(view['cases'])}", items=items)


def vla_task_summary(view: dict | None) -> str:
    if view is None:
        return ""
    identity = view.get("instance_identity", {})
    benchmark = identity.get("benchmark") or identity.get("task", {}).get("benchmark")
    return _domain_task_summary(
        index=DOMAIN_INDEX["vla"],
        domain="VLA",
        heading="Embodied task execution",
        intro="Task context, recorded video, and execution evidence for each condition.",
        task_title=view["case_title"],
        task_copy=view["task_instruction"],
        facts=(
            ("benchmark", str(benchmark).upper() if benchmark else "UNKNOWN"),
            ("case", view["case_id"]),
            ("conditions", len(view["conditions"])),
            ("success criterion", "official environment completion"),
        ),
        source_label="RECORDED TRAJECTORIES",
    )


def vla_workflow(view: dict | None) -> str:
    if view is None:
        return ""
    steps = [one["environment_steps"] for one in view["conditions"]]
    total_steps = sum(steps) if all(value is not None for value in steps) else "UNKNOWN"
    workflow = _domain_workflow(
        title="Observation → reasoning → action → environment feedback",
        copy=(
            "Each condition is replayed through the same task and outcome contract; "
            "the event stream exposes where their control paths differ."
        ),
        badge=f"{total_steps} ENV STEPS",
        nodes=(
            ("Observe scene", "Episode frames expose objects, robot state, and task progress."),
            ("Select control", "The agentic condition can plan and invoke its declared tools."),
            ("Execute VLA chunk", "VLA actions advance the robot for a bounded control horizon."),
            ("Read feedback", "New observations trigger correction, continuation, or termination."),
            ("Verify outcome", "The environment records official success and termination reason."),
        ),
    )
    branches = (
        "<div class=workflow-branches>"
        + "".join(
            f"<div class=workflow-branch><b>{esc(condition['display_name'])}</b> · "
            f"{esc(', '.join(condition['tool_grant']) or 'tool grant unavailable')} · "
            f"{esc(condition['vla_calls'] if condition['vla_calls'] is not None else 'unknown')}"
            " VLA calls</div>"
            for condition in view["conditions"]
        )
        + "</div>"
    )
    return workflow.replace("</section>", branches + "</section>")


def vla_loop_summary(view: dict) -> str:
    """Compact condition outcomes for the shared overview block."""

    cards = []
    for condition in view["conditions"]:
        result = (
            "UNKNOWN"
            if condition["official_success"] is None
            else "SUCCESS"
            if condition["official_success"]
            else "NOT SUCCESSFUL"
        )
        steps = condition["environment_steps"]
        calls = condition["vla_calls"]
        cards.append(
            f"""<article class=loop-summary-card><span>{esc(condition["display_name"])}</span>
  <b>{result}</b><p>{esc(condition["termination_reason"])}</p>
  <div><small>{esc(steps if steps is not None else "unknown")} env steps</small>
    <small>{esc(calls if calls is not None else "unknown")} VLA calls</small>
    <small>{esc(_seconds(condition["wall_time_s"]))}</small></div></article>"""
        )
    return f"""<div class=loop-summary-grid aria-label="VLA condition loop summary">
  {"".join(cards)}
</div>"""


def vla_step_details(view: dict) -> str:
    """Project every visible VLA trajectory event into the shared detail-card grammar."""

    groups = []
    for condition in view["conditions"]:
        cards = []
        if condition.get("accounting") is not None:
            accounting = condition["accounting"]
            cards.append(
                "<details class=math-step><summary>Execution accounting · "
                f"{esc(accounting['status'])} · {esc(accounting['scope'])}</summary>"
                "<div class=math-step-body><pre>"
                f"{esc(json.dumps(accounting, indent=2))}</pre></div></details>"
            )
        for index, event in enumerate(condition["events"], start=1):
            status_class = "valid" if event["status"] == "complete" else ""
            end = event["end_time_s"]
            duration = (
                "—"
                if end is None or event["time_s"] is None
                else _seconds(max(0, end - event["time_s"]))
            )
            stats = "".join(
                (
                    _metric_stat("time", _seconds(event["time_s"])),
                    _metric_stat("duration", duration),
                    _metric_stat("category", event["category"]),
                    _metric_stat("status", event["status"], good=event["status"] == "complete"),
                )
            )
            cards.append(
                f"""<details class=math-step>
  <summary><span class=math-step-index>{index:02d}</span>
    <span class=math-step-title><b>{esc(event["label"])}</b>
      <span>{esc(event["kind"])} · {_seconds(event["time_s"])}</span></span>
    <span class="math-step-status {status_class}">{esc(event["category"])}</span></summary>
  <div class=math-step-body><article class=proposal-copy><h4>TRAJECTORY OUTPUT</h4>
    <p>{esc(event["text"] or "No text payload recorded for this action.")}</p></article>
    <div class=math-stats>{stats}</div></div>
</details>"""
            )
        groups.append(
            f"""<section class=vla-detail-group><header><div><span>CONDITION</span>
  <h3>{esc(condition["display_name"])}</h3></div>
  <b>{len(condition["events"])} / {condition["event_count"]} EVENTS</b></header>
  <div class=math-steps>{"".join(cards)}</div></section>"""
        )
    return "".join(groups)


def vla_comparison_pending() -> str:
    """Honest VLA media/trajectory shell while the matched bundle is pending."""

    rows = (
        ("Video-aligned event", "Playback time will select the active execution event."),
        ("Agent / VLA action", "Planning and vla_act calls will remain visibly distinct."),
        (
            "Outcome & provenance",
            "Backend result, tool grant, and instance identity stay auditable.",
        ),
    )
    trajectory = "".join(
        f"<div class=trajectory-row><b>{esc(title)}</b><span>{esc(copy)}</span></div>"
        for title, copy in rows
    )
    return f"""<div class=domain-heading><div><span class=index>02 · VLA</span>
  <h2>Video + execution trajectory</h2>
  <p>The robotics comparison pattern is reserved here without presenting
  historical data as a new run.</p></div>
  <span class="source-chip pending">DATA PENDING</span></div>
<div class=vla-shell>
  <div class=vla-media><div class=vla-media-empty><span class=vla-camera>▶</span>
    <strong>Matched episode video will appear here</strong>
    <p>Upload the VLA bundle to activate synchronized playback, preview windows,
    and the timeline cursor.</p>
  </div></div>
  <aside class=trajectory-shell><div class=trajectory-head><b>EXECUTION TRAJECTORY</b>
    <span>video-synchronized · newest active event</span></div>
    <div class=trajectory-empty>{trajectory}</div>
  </aside>
</div>"""


def vla_comparison(view: dict) -> str:
    """Render a real normalized VLA bundle in the shared Workbench shell."""

    runs = "".join(_vla_run(condition) for condition in view["conditions"])
    eligibility = (
        "EVALUATION EVIDENCE"
        if view["comparison_status"] == "single_run"
        else "HISTORICAL REFERENCE"
    )
    if view["positive_demo_eligibility"]:
        eligibility = "VERIFIED AGENTIC WIN"
    return f"""<section class=domain-section data-section=results>
<header class=section-head><div>
  <span class=section-kicker>EXECUTION RESULTS</span>
  <h3>Condition comparison</h3>
  <p>Recorded control paths and auditable outcomes.</p></div>
  <b>{eligibility}</b></header>
<div class=vla-notice>{esc(view["provenance_notice"])}</div>
<div class=vla-case-head><div><span class=hero-kicker>{esc(view["case_id"])}</span>
  <h3>{esc(view["case_title"])}</h3><p>{esc(view["task_instruction"])}</p></div>
  <span class=source-chip>{esc(view["comparison_status"]).replace("_", " ")}</span></div>
<div class=vla-runs>{runs}</div>{_vla_sync_script()}</section>"""


def _vla_run(condition: dict) -> str:
    result = (
        "unknown"
        if condition["official_success"] is None
        else "success"
        if condition["official_success"]
        else "failure"
    )
    result_label = (
        "outcome unavailable"
        if condition["official_success"] is None
        else "official success"
        if condition["official_success"]
        else "not successful"
    )
    events = "".join(_vla_event(event) for event in condition["events"])
    video = condition["video"]
    duration = float(video["duration_s"] or 0)
    segments = "".join(
        f'<i class=vla-segment style="left:{100 * float(segment["start_s"]) / duration:.3f}%;'
        f'width:{100 * (float(segment["end_s"]) - float(segment["start_s"])) / duration:.3f}%" '
        f'title="{esc(segment.get("label", "preview"))}"></i>'
        for segment in video["preview_segments"]
        if duration > 0
    )
    metrics = (
        ("result", result),
        ("env steps", condition["environment_steps"]),
        ("VLA calls", condition["vla_calls"]),
        (
            "handler entries" if condition.get("accounting") else "tool calls",
            condition["tool_calls"],
        ),
        ("wall time", _seconds(condition["wall_time_s"])),
        ("events shown", f"{len(condition['events'])} / {condition['event_count']}"),
    )
    metric_cards = "".join(
        f'<div><span>{esc(label)}</span><b title="{esc(value)}">{esc(value)}</b></div>'
        for label, raw_value in metrics
        for value in ("unknown" if raw_value is None else raw_value,)
    )
    tools = ", ".join(condition["tool_grant"]) or "tool grant unavailable"
    media = (
        f'<video controls playsinline preload=metadata src="{esc(video["url"])}"></video>'
        if video.get("url")
        else f"<p>Video: {esc(video.get('status', 'unavailable'))}</p>"
    )
    return f"""<article class="vla-run {esc(condition["id"])}" data-vla-run>
  <header class=vla-run-head><div><h4>{esc(condition["display_name"])}</h4>
    <p>{esc(tools)}</p></div><span class="vla-result {result}">{result_label}</span></header>
  <div class=vla-run-body><div class=vla-video-column><div class=vla-video-wrap>
    {media}
    <span class=vla-phase>FULL REPLAY · {esc(_seconds(video["duration_s"]))}</span></div></div>
    <section class=vla-stream><div class=vla-stream-head><b>EXECUTION TRAJECTORY</b>
      <span>{condition["event_count"]} recorded events</span></div>
      <div class=vla-events>{events}</div></section></div>
  <div class=vla-metrics>{metric_cards}</div>
  <div class=vla-timeline>{segments}<i class=vla-cursor></i></div>
</article>"""


def _vla_event(event: dict) -> str:
    text = str(event["text"])
    if len(text) > 420:
        text = text[:419] + "…"
    time_attribute = "" if event["time_s"] is None else f' data-time="{float(event["time_s"]):.6f}"'
    return f"""<article class=vla-event{time_attribute}
  data-category="{esc(event["category"])}"><div class=vla-event-head>
  <b>{esc(event["label"])}</b><span>{esc(event["kind"])}</span></div>
  <p>{esc(text)}</p></article>"""


def _seconds(value: object) -> str:
    if value is None:
        return "—"
    seconds = float(value)
    if seconds >= 60:
        return f"{int(seconds // 60)}m {seconds % 60:.1f}s"
    return f"{seconds:.1f}s"


def _vla_sync_script() -> str:
    return """<script>
document.querySelectorAll('[data-vla-run]').forEach((card) => {
  const video = card.querySelector('video');
  if (!video) return;
  const stream = card.querySelector('.vla-events');
  const events = [...card.querySelectorAll('.vla-event[data-time]')];
  const cursor = card.querySelector('.vla-cursor');
  let active = null;
  const update = () => {
    const duration = Number.isFinite(video.duration) ? video.duration : 0;
    if (duration > 0) cursor.style.left = `${Math.min(100, video.currentTime / duration * 100)}%`;
    let next = null;
    for (const event of events) {
      if (Number(event.dataset.time) <= video.currentTime) next = event; else break;
    }
    if (next === active) return;
    if (active) active.classList.remove('active');
    active = next;
    if (!active) return;
    active.classList.add('active');
    if (!video.paused) {
      stream.scrollTo({top: Math.max(0, active.offsetTop - 120), behavior: 'smooth'});
    }
  };
  video.addEventListener('timeupdate', update);
  card.querySelector('.vla-timeline').addEventListener('click', (event) => {
    if (!Number.isFinite(video.duration)) return;
    const bounds = event.currentTarget.getBoundingClientRect();
    video.currentTime = (event.clientX - bounds.left) / bounds.width * video.duration;
    update();
  });
});
</script>"""
