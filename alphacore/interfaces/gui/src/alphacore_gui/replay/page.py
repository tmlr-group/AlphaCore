"""Page presentation for the saved execution workbench."""

from __future__ import annotations

import html
from pathlib import Path

from .state import href, page_href

STYLE = (Path(__file__).parent / "static/workbench.css").read_text(encoding="utf-8")

DOMAIN_ORDER = (("math", "MATH"), ("bio", "BIO"), ("vla", "VLA"))

DOMAIN_INDEX = {key: f"{index:02d}" for index, (key, _) in enumerate(DOMAIN_ORDER, start=1)}


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _run_sidebar(*, domain: str, title: str, items: str) -> str:
    return f"""<aside class="panel run-sidebar" data-run-domain={esc(domain.lower())}>
  <header class=run-sidebar-head><span>{esc(domain)} RUNS</span><h2>{esc(title)}</h2></header>
  <div class=runs>{items}</div>
</aside>"""


def empty_run_sidebar(domain: str) -> str:
    return _run_sidebar(
        domain=domain,
        title="No recorded runs",
        items="<p class=sub>No compatible data source is attached.</p>",
    )


def workbench_blocks(*, overview: str, replay: str, details: str) -> str:
    """One immutable three-block information architecture for BIO, VLA, and MATH."""

    blocks = (
        (
            "01",
            "OVERVIEW",
            "Task, workflow, and loop summary",
            "Understand the objective and evolution contract before inspecting execution.",
            overview,
            "SHARED VIEW",
        ),
        (
            "02",
            "STEP REPLAY",
            "Media and LLM trajectory",
            "Replay each step while keeping model reasoning and tool activity synchronized.",
            replay,
            "SHARED VIEW",
        ),
        (
            "03",
            "STEP DETAILS",
            "Proposals and statistics",
            "Audit the complete proposal text, status, timing, and measured outcome per step.",
            details,
            "SHARED VIEW",
        ),
    )
    return _workbench_blocks(blocks)


def _workbench_blocks(blocks: tuple[tuple[str, str, str, str, str, str], ...]) -> str:
    """Render one three-block Workbench while callers own domain wording."""

    return "".join(
        f"""<section class=workbench-block data-workbench-block={index}>
  <header class=workbench-block-head><span class=workbench-block-index>{index}</span>
    <div class=workbench-block-title><span>{esc(kicker)}</span><h2>{esc(title)}</h2>
      <p>{esc(copy)}</p></div><b>{esc(badge)}</b></header>
  <div class=workbench-block-body>{body}</div>
</section>"""
        for index, kicker, title, copy, body, badge in blocks
    )


def unified_navigation(page: str, run: Path | None) -> str:
    """Sticky, compact navigation for the three-domain presentation."""

    links = []
    for key, label in DOMAIN_ORDER:
        destination = href(run, "bio") if key == "bio" and run is not None else page_href(key)
        links.append(
            f'<a class="{"active" if page == key else ""}" href="{esc(destination)}">'
            f"{DOMAIN_INDEX[key]} {label}</a>"
        )
    return f"""<nav class=unified-nav aria-label="Workbench pages">
  <div class=unified-brand><i>A</i><span>ALPHAAPOLLO · EVOLUTION WORKBENCH</span></div>
  <div class=domain-links>{"".join(links)}</div><span class=page-position>PAGE {page.upper()}</span>
</nav>"""


def _domain_task_summary(
    *,
    index: str,
    domain: str,
    heading: str,
    intro: str,
    task_title: str,
    task_copy: str,
    facts: tuple[tuple[str, object], ...],
    source_label: str,
    extension: str = "",
) -> str:
    """Shared task-first information hierarchy for every domain page."""

    fact_cards = "".join(
        f"<div class=task-fact><span>{esc(label)}</span><b>{esc(value)}</b></div>"
        for label, value in facts
    )
    return f"""<section class=domain-task data-section=task>
<div class=domain-heading><div><span class=index>{esc(index)} · {esc(domain)}</span>
  <h2>{esc(heading)}</h2><p>{esc(intro)}</p></div>
  <span class="source-chip ready">{esc(source_label)}</span></div>
<div class=bio-task-grid>
  <article class=task-brief><span class=kicker>TASK DESCRIPTION</span>
    <h3>{esc(task_title)}</h3><p>{esc(task_copy)}</p></article>
  <div class=task-facts>{fact_cards}</div>
</div>{extension}</section>"""


def _domain_workflow(
    *, title: str, copy: str, badge: str, nodes: tuple[tuple[str, str], ...]
) -> str:
    items = []
    for index, (label, detail) in enumerate(nodes, start=1):
        items.append(
            f"<article class=workflow-node><i>{index:02d}</i><b>{esc(label)}</b>"
            f"<small>{esc(detail)}</small></article>"
        )
        if index < len(nodes):
            items.append("<span class=workflow-arrow aria-hidden=true></span>")
    return f"""<section class=domain-workflow data-section=workflow>
  <header class="section-head domain-workflow-head"><div>
    <span>WORKFLOW</span><h3>{esc(title)}</h3>
    <p>{esc(copy)}</p></div><b>{esc(badge)}</b></header>
  <div class=workflow-strip>{"".join(items)}</div>
</section>"""


def _metric_stat(label: str, value: object, *, suffix: str = "", good: bool = False) -> str:
    if value is None:
        display = "—"
    elif isinstance(value, float):
        display = f"{value:.3f}{suffix}"
    else:
        display = f"{value}{suffix}"
    return (
        f"<div class=math-stat><span>{esc(label)}</span>"
        f'<b class="{"good" if good else ""}">{esc(display)}</b></div>'
    )


def page(title: str, left: str, right: str) -> str:
    side = f'<div class="col side">{left}</div>' if left else ""
    layout = "wrap" if left else "wrap one-column"
    return f"""<!doctype html>
<html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1">
<title>{esc(title)}</title><style>{STYLE}</style>
<link rel=stylesheet href="/ui-assets/bio_evolution.css">
<link rel=stylesheet href="/ui-assets/math_replay.css"></head>
<body><div class="{layout}">
  {side}
  <div class=col>{right}</div>
</div></body></html>"""
