"""Bio presentation for the saved execution workbench."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from .page import (
    DOMAIN_INDEX,
    _domain_task_summary,
    _domain_workflow,
    _metric_stat,
    _run_sidebar,
    esc,
)
from .state import href

METRICS = {
    "recall_at_budget": "fraction of real hits recovered within the fixed proposal budget",
    "recall_at_fdr": "best recall at or below the fixed false-discovery-rate threshold",
}


def bio_run_sidebar(runs: list[Path], current: Path | None) -> str:
    """BIO owns discovery run enumeration and selection."""

    items = "".join(
        f'<a class="{"on" if run == current else ""}" href="{esc(href(run, "bio"))}">'
        f"<span>{esc(run.name)}</span><span class=mono>{esc(run.parent.name)}</span></a>"
        for run in runs
    )
    return _run_sidebar(domain="BIO", title=f"Recorded runs · {len(runs)}", items=items)


def bio_drug_task_summary(view: dict) -> str:
    """Explain the drug ranking problem before showing execution evidence."""

    task = view["task"]
    baseline = view["baseline"]
    extension = f"""<div class=drug-task-contract>
  <article><span>REQUIREMENT</span><b>Which predictions should we verify first?</b>
    <p>Return one ranking of all {task["candidate_count"]} compound-dose conditions.
    Conditions where STATE is no better than predicting no change should rise to
    the top.</p></article>
  <article><span>METRIC · HIGHER IS BETTER</span><b>Recall @ top 5% budget</b>
    <p>Inspect only {baseline["budget_count"]} conditions. Score the fraction of all
    {baseline["failure_count"]} held-out STATE failures recovered there.</p>
    <code>recovered failures / {baseline["failure_count"]}</code></article>
  <article><span>OPTIMIZATION TARGET</span><b>Improve the verification order</b>
    <p>AlphaApollo may combine label-free STATE response and sandboxed chemistry
    evidence, then retain a ranking only when hidden evaluation improves.</p></article>
  <aside><b>NOT DRUG HIT DISCOVERY</b><span>This task measures virtual-cell reliability.
    It does not measure therapeutic benefit, toxicity, or clinical efficacy.</span></aside>
</div>"""
    return _domain_task_summary(
        index=DOMAIN_INDEX["bio"],
        domain="BIO",
        heading="Find virtual-cell predictions that need review",
        intro="Budgeted model-failure retrieval over real Tahoe compound-dose conditions.",
        task_title="Prioritize unreliable STATE predictions",
        task_copy=(
            "Given one C32 cell context and a fixed drug library, rank every compound-dose "
            "condition so limited secondary-model or wet-lab checks are spent where STATE "
            "is most likely to mislead."
        ),
        facts=(
            ("query", f"{task['context']} cell context"),
            ("gallery", f"{task['candidate_count']} conditions"),
            ("hidden positives", f"{baseline['failure_count']} model failures"),
            ("verification budget", f"top 5% · {baseline['budget_count']} conditions"),
        ),
        source_label="REAL TAHOE TASK",
        extension=extension,
    )


def bio_drug_workflow(view: dict) -> str:
    """Show the measured target and the intended optimization loop."""

    workflow = _domain_workflow(
        title="Compound → virtual response → priority ranking → hidden evaluation",
        copy=(
            "Public evidence is available while ranking; measured Tahoe response losses "
            "join only inside the evaluator."
        ),
        badge="5% FIXED BUDGET",
        nodes=(
            ("Choose condition", "A frozen compound and dose in the C32 cell context."),
            ("Predict response", "STATE produces a 64 × 2,000 expression response."),
            ("Read evidence", "RDKit descriptors and STATE summaries remain label-free."),
            ("Rank for review", "AlphaApollo proposes which conditions to verify first."),
            ("Score privately", "Recall@5% reveals only aggregate ranking quality."),
        ),
    )
    evolution = view.get("evolution")
    loop_copy = (
        f"15 rounds recorded · accepted head {evolution['recall_at_5pct']:.3f} · "
        "rejected proposals rolled back"
        if evolution
        else "propose → score → retain best or revise; drug-loop result is not recorded yet"
    )
    loop_label = "ALPHAAPOLLO LOOP" if evolution else "TARGET ALPHAAPOLLO LOOP"
    branches = f"""<div class=workflow-branches>
  <div class=workflow-branch><b>{loop_label}</b> · {loop_copy}</div>
  <div class="workflow-branch direct"><b>CURRENT GPU4 ACCEPTANCE PATH</b> · run STATE →
    inspect six conditions → verify tool, receipt, and UI composition</div>
</div>"""
    return workflow.replace("</section>", branches + "</section>")


def bio_drug_run_summary(view: dict) -> str:
    """Contrast VC-only and AlphaApollo without inventing an unmeasured lift."""

    baseline = view["baseline"]
    inference = view["inference"]
    evolution = view.get("evolution")
    panel_failures = sum(row["released_state"]["model_failure"] for row in view["candidates"])
    if evolution:
        apollo_score = evolution["recall_at_5pct"]
        delta = evolution["delta"]
        relative = delta / baseline["recall_at_5pct"] if baseline["recall_at_5pct"] else 0.0
        apollo_hits = round(apollo_score * baseline["failure_count"])
        apollo_result = (
            f"<strong>{apollo_score:.3f}</strong><p>"
            f"{apollo_hits}/{baseline['failure_count']} failures "
            f"recovered in the same top {baseline['budget_count']}; "
            f"{relative:+.0%} relative lift.</p>"
        )
        badge = "MEASURED LIFT"
        delta_label = f"Δ +{delta:.3f}"
        trajectory = _drug_evolution_trajectory(evolution)
    else:
        apollo_result = (
            "<strong>NOT RUN</strong><p>No optimized ranking or measured lift is available. "
            "The architecture is richer; superiority becomes factual only when its recorded "
            f"Recall@5% exceeds {baseline['recall_at_5pct']:.3f}.</p>"
        )
        badge = "MEASURED LIFT PENDING"
        delta_label = "Δ PENDING"
        trajectory = ""
    return f"""<section class="domain-section drug-method-comparison" data-section=comparison>
  <header class=section-head><div><span class=section-kicker>METHOD COMPARISON</span>
    <h3>Why AlphaApollo can improve over the VC-only baseline</h3>
    <p>Both methods use STATE. The difference is whether its signal becomes a fixed
      one-pass ranking or evidence inside an evaluated revision loop.</p></div>
    <b>{badge}</b></header>
  <div class=drug-method-grid>
    <article class=drug-method-card><span>VC-ONLY · FIXED BASELINE</span>
      <h4>Rank once by STATE effect RMS</h4>
      <dl><div><dt>Evidence</dt><dd>one released VC response-strength scalar</dd></div>
        <div><dt>Search</dt><dd>none · fixed descending order</dd></div>
        <div><dt>Feedback</dt><dd>none</dd></div></dl>
      <strong>{baseline["recall_at_5pct"]:.3f}</strong>
      <p>{baseline["hits_at_budget"]}/{baseline["failure_count"]} failures recovered in
        the top {baseline["budget_count"]}.</p></article>
    <div class=drug-versus><span>VS</span><i>→</i><b>{delta_label}</b></div>
    <article class="drug-method-card apollo"><span>ALPHAAPOLLO · ADAPTIVE RANKER</span>
      <h4>Combine evidence, score, retain, and revise</h4>
      <dl><div><dt>Evidence</dt><dd>STATE response + RDKit profile/similarity</dd></div>
        <div><dt>Search</dt><dd>iterative ranking proposals</dd></div>
        <div><dt>Feedback</dt><dd>aggregate Recall@5% · accept or rollback</dd></div></dl>
      {apollo_result}</article>
  </div>
  {trajectory}
  <div class=drug-advantage-grid>
    <article><b>01 · OBJECTIVE-ALIGNED</b><p>Optimizes the fixed-budget retrieval metric,
      instead of assuming response magnitude is the right proxy.</p></article>
    <article><b>02 · MULTI-EVIDENCE</b><p>Can distinguish compounds with similar VC magnitude
      using task-bound chemical descriptors and similarity.</p></article>
    <article><b>03 · ADAPTIVE & AUDITABLE</b><p>Each proposal is scored; improvements are
      retained, regressions roll back, and sandbox receipts preserve the evidence
      trail.</p></article>
  </div>
  <div class=drug-acceptance-strip><b>CURRENT GPU4 EVIDENCE</b>
    <span>{len(view["candidates"])} preselected conditions · {panel_failures} failures ·
      {inference["duration_s"]:.2f}s · {esc(inference["gpu"]["name"])}</span>
    <small>Proves model + tools + UI composition, not AlphaApollo metric lift.</small></div>
</section>"""


def _drug_evolution_trajectory(evolution: dict) -> str:
    """Draw candidate scores and the retained head as an honest search trajectory."""

    rounds = evolution["rounds"]
    width, height = 680, 190
    left, top, plot_width, plot_height = 42, 18, 620, 125
    step = plot_width / max(1, len(rounds) - 1)

    proposal_points = []
    head_points = []
    dots = []
    head_score = float(rounds[0]["recall_at_5pct"])
    for index, row in enumerate(rounds):
        score = float(row["recall_at_5pct"])
        if row["status"] == "accepted":
            head_score = score
        x = left + index * step
        proposal_y = top + (1 - score) * plot_height
        head_y = top + (1 - head_score) * plot_height
        proposal_points.append(f"{x:.2f},{proposal_y:.2f}")
        head_points.append(f"{x:.2f},{head_y:.2f}")
        dots.append(
            f'<circle class="{esc(row["status"])}" cx="{x:.2f}" cy="{proposal_y:.2f}" '
            f'r="4"><title>round {row["round"]} · Recall@5% {score:.3f} · '
            f"{esc(row['status'])}</title></circle>"
        )
    grid = "".join(
        f'<line x1="{left}" x2="{left + plot_width}" y1="{y}" y2="{y}"/>'
        f'<text x="8" y="{y + 3}">{label}</text>'
        for label, y in (("1.0", top), ("0.5", top + plot_height / 2), ("0.0", top + plot_height))
    )
    labels = "".join(
        f'<text x="{left + index * step:.2f}" y="{height - 15}" text-anchor="middle">'
        f"{'S' if index == 0 else index}</text>"
        for index in range(len(rounds))
        if index == 0 or index % 3 == 0 or index == len(rounds) - 1
    )
    return f"""<div class="drug-trajectory drug-trajectory-line">
  <div><span>RECORDED SEARCH TRAJECTORY</span><b>GPT-5.6 SOL · HIGH · 15 ROUNDS</b></div>
  <svg viewBox="0 0 {width} {height}" role=img
    aria-label="Recall at 5 percent by drug evolution round">{grid}
    <polyline class=drug-proposal-line points="{" ".join(proposal_points)}"/>
    <polyline class=drug-head-line points="{" ".join(head_points)}"/>
    {"".join(dots)}{labels}</svg>
  <footer><span>gray · tested proposal</span><span>cyan · retained head</span>
    <strong>best {evolution["recall_at_5pct"]:.3f}</strong></footer>
</div>"""


def bio_drug_replay(view: dict) -> str:
    """Replay drug evidence inside the same media-and-trajectory shell as gene runs."""

    payload = json.dumps({"candidates": view["candidates"]}, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    baseline = view["baseline"]
    evolution = view.get("evolution")
    if evolution:
        score = f"{evolution['recall_at_5pct']:.3f}"
        recovered = round(evolution["recall_at_5pct"] * baseline["failure_count"])
        result = (
            f"+{evolution['delta']:.3f} vs VC-only · "
            f"{recovered}/{baseline['failure_count']} failures recovered"
        )
        loop_status = f"{evolution['rounds_completed']} ROUNDS"
        strategy = evolution["accepted_head"]
        trajectory = _drug_evolution_trajectory(evolution)
    else:
        score = "NOT RUN"
        result = "No optimized ranking or measured lift is recorded"
        loop_status = "LOOP PENDING"
        strategy = "GPU acceptance only"
        trajectory = ""
    return f"""<section class="bio-live bio-drug-live" data-bio-drug-replay
  data-bio-replay-shell>
  <div class=bio-live-controls><div class=bio-run-chip>GPU4 ACCEPTANCE · SIX CONDITIONS</div>
    <div class=bio-play-controls><button type=button data-drug-previous>←</button>
      <button type=button data-drug-play>▶ PLAY</button>
      <button type=button data-drug-next>→</button></div></div>
  <div class=bio-live-grid><article class=bio-replay-media>
    <header><b>LIVE VIRTUAL CELL RESPONSE</b>
      <span>Compound + dose → predicted response → review priority</span></header>
    <div class=bio-replay-scrubber><div><span>CONDITION SCRUBBER</span>
      <b data-drug-field=position>01 / {len(view["candidates"]):02d}</b></div>
      <input class=bio-slider data-drug-slider type=range min=0
        max={len(view["candidates"]) - 1} value=0
        aria-label="Choose GPU-tested drug condition"></div>
    <div class=drug-story>
      <article class=drug-stage-card><span>01 · PERTURB</span>
        <img class=drug-molecule data-drug-molecule
          alt="RDKit two-dimensional molecular structure">
        <small class=drug-profile-note>RDKIT 2D STRUCTURE · CANONICAL SMILES</small>
        <strong data-drug-field=compound>—</strong><b data-drug-field=dose>—</b>
        <em data-drug-field=formula>—</em><code data-drug-field=smiles>—</code>
        <div class=drug-descriptors><span data-drug-field=weight>MW —</span>
          <span data-drug-field=logp>LOGP —</span>
          <span data-drug-field=tpsa>TPSA —</span></div></article>
      <div class=bio-story-arrow><i></i><span>STATE</span></div>
      <article class=drug-stage-card><span>02 · VIRTUAL CELL</span>
        <div class=bio-matrix-head><b>VC FEATURE-RESPONSE PROFILE</b><i>Δ VS CONTROL</i></div>
        <svg class=drug-response-profile data-drug-profile viewBox="0 0 420 190" role=img
          aria-label="Mean STATE feature response across displayed pseudobulk outputs">
          <line class=drug-profile-zero x1=18 x2=402 y1=95 y2=95/>
          <polyline data-drug-profile-line points=""/>
          {"".join('<circle data-drug-profile-point r="4"/>' for _ in range(12))}</svg>
        <div class=bio-matrix-axis><span>MEAN OF 8 DISPLAYED OUTPUT ROWS</span>
          <span>12 TOP |Δ| FEATURES</span></div>
        <strong data-drug-field=effect>—</strong><b>GPU FORWARD EFFECT RMS</b>
        <p data-drug-field=features>—</p></article>
      <div class=bio-story-arrow><i></i><span>READOUT</span></div>
      <article class=drug-stage-card data-drug-evaluator><span>03 · RESPONSE QUALITY</span>
        <strong data-drug-field=verdict>—</strong><p data-drug-field=verdictCopy>—</p>
        <div class=drug-loss-head><span>RESPONSE MSE · LOWER IS BETTER</span></div>
        <div class=drug-loss><label>STATE MSE <i data-drug-state-bar></i>
          <b data-drug-field=stateLoss>—</b></label>
          <label>No-change MSE <i data-drug-floor-bar></i>
          <b data-drug-field=floorLoss>—</b></label></div>
        <small>Labels join only after inference. A STATE loss no better than the
          no-change control marks a high-priority review condition.</small></article>
    </div>
    <div class=drug-panel-caveat><b>DISPLAY NOTE</b><span>The acceptance input repeats the
      official C32 control-reference pseudobulk. Matrix rows validate the checkpoint path;
      they do not show biological single-cell variation.</span></div>
    <footer class=bio-canvas-footer><span>ACTUAL CHECKPOINT OUTPUT · 64 ROWS × 2,000 HVGS</span>
      <span>RDKit {esc(view["chemistry"]["rdkit_revision"])} · SANDBOX EXIT 0</span></footer>
  </article><aside class=bio-live-stats>
    <div class=bio-round-readout><div><strong data-drug-field=sidePosition>01</strong>
      <span> / {len(view["candidates"]):02d} CONDITIONS</span></div>
      <span class=bio-live-status data-drug-field=sideStatus>RECORDED</span></div>
    <div class=bio-primary-score><span>ALPHAAPOLLO RECALL @ FIXED 5% BUDGET</span>
      <strong>{score}</strong><b>{result}</b></div>
    <div class=bio-replay-baseline><span>VC-ONLY BASELINE</span>
      <strong>{baseline["recall_at_5pct"]:.3f}</strong>
      <b>{baseline["hits_at_budget"]}/{baseline["failure_count"]} failures ·
        top {baseline["budget_count"]}</b></div>
    <div class=bio-live-metrics>
      <div><span>Loop status</span><b>{loop_status}</b></div>
      <div><span>Task conditions</span><b>{view["task"]["candidate_count"]}</b></div>
      <div><span>Review budget</span><b>{baseline["budget_count"]}</b></div>
      <div><span>GPU forward</span><b>{view["inference"]["duration_s"]:.2f}s</b></div></div>
    {trajectory}
    <article class=bio-llm-output><span>LLM OUTPUT TRAJECTORY</span>
      <b>{esc(strategy)}</b><p>{esc(result)}</p></article>
    <div class=bio-evidence-tray>
      <article><span>STATE TOOL CALL</span>
        <p data-drug-field=sideEvidence>GPU response</p></article>
      <article><span>RDKIT EVIDENCE</span>
        <p>Structure · formula · descriptors · similarity</p></article>
      <article><span>SANDBOX DECISION</span><p>Aggregate metric accepts improvement;
        regressions roll back.</p></article></div>
  </aside></div>
</section>
<script id=bio-drug-data type=application/json>{payload}</script>
<script src="/ui-assets/bio_drug_replay.js"></script>"""


def bio_drug_details(view: dict) -> str:
    """Recorded candidate outcomes and immutable run receipts."""

    rows = []
    for candidate in view["candidates"]:
        released = candidate["released_state"]
        forward = candidate["gpu_forward"]
        outcome = "HIGH PRIORITY" if released["model_failure"] else "LOWER PRIORITY"
        rows.append(
            f"""<tr><td><b>{esc(candidate["compound"])}</b>
    <small>{candidate["dose_um"]:g} µM</small></td>
  <td class=num>{forward["effect_rms"]:.4f}</td>
  <td class=num>{released["predicted_effect_rms"]:.4f}</td>
  <td class=num>{released["state_mse_delta"]:.4f} / {released["no_change_mse_delta"]:.4f}</td>
  <td><span class="drug-outcome
    {"high" if released["model_failure"] else "lower"}">{outcome}</span></td></tr>"""
        )
    inference = view["inference"]
    receipt = view["chemistry"]["sandbox_receipt"]
    evolution = view.get("evolution")
    result_copy = (
        f"AlphaApollo {evolution['recall_at_5pct']:.3f} · Δ +{evolution['delta']:.3f}"
        if evolution
        else "AlphaApollo pending."
    )
    return f"""<section class=drug-detail>
  <header class=section-head><div><span class=section-kicker>RECORDED EVIDENCE</span>
    <h3>Why each condition is—or is not—a review priority</h3>
    <p>The evaluator compares STATE response MSE with the no-change MSE floor.</p>
    </div><b>6 / 6 COMPLETE</b></header>
  <div class=drug-baseline-note><b>STATE-SIGNAL BASELINE</b>
    <strong>{view["baseline"]["recall_at_5pct"]:.3f}</strong>
    <span>{view["baseline"]["hits_at_budget"]} / {view["baseline"]["failure_count"]}
      failures recovered in the top {view["baseline"]["budget_count"]};
      {result_copy}</span></div>
  <div class=drug-table-wrap><table class=drug-table><thead><tr><th>condition</th>
    <th>fresh GPU RMS</th><th>released RMS</th><th>STATE / no-change MSE</th>
    <th>review priority</th>
    </tr></thead><tbody>{"".join(rows)}</tbody></table></div>
  <div class=drug-receipts><span>CHECKPOINT
    <code>{esc(inference["checkpoint_sha256"][:16])}…</code></span>
    <span>OUTPUT <code>{esc(inference["output_sha256"][:16])}…</code></span>
    <span>CHEMISTRY IMAGE <code>{esc(receipt["image_digest"][:23])}…</code></span></div>
</section>"""


def bio_task_summary(view: dict) -> str:
    """The BIO task description before its workflow and loop summary."""

    task = view["task_detail"]
    matrix_view = view.get("response_matrix_view", {})
    matrix_profiles = matrix_view.get("profiles", {}) if matrix_view.get("available") else {}
    return _domain_task_summary(
        index=DOMAIN_INDEX["bio"],
        domain="BIO",
        heading="Scientific discovery loop",
        intro="Task context and scientific workflow precede the evolution evidence.",
        task_title=task["phenotype"],
        task_copy=task["scope_note"],
        facts=(
            ("dataset", task["dataset"]),
            ("split", task["split"]),
            ("candidates", task["candidate_count"]),
            ("objective", " · ".join(task["metrics"])),
        ),
        source_label="RECORDED RUN",
        extension=_bio_ml_task_brief(view, matrix_profiles),
    )


def bio_baseline_comparison(view: dict) -> str:
    """Compare the accepted AlphaApollo head with a strictly matched VC-only baseline."""

    comparison = view.get("baseline_comparison")
    if comparison is None:
        return """<section class=domain-section data-section=baseline>
  <header class=section-head><div><span class=section-kicker>CONTROL COMPARISON</span>
    <h3>AlphaApollo vs VC-only baseline</h3>
    <p>No baseline with the same task, checkpoint, and PerturbHD revision is attached.</p>
    </div><b>BASELINE NOT ATTACHED</b></header>
</section>"""

    def metric_cells(metrics: Mapping[str, float], *, delta: bool = False) -> str:
        cells = []
        for metric in METRICS:
            value = metrics[metric]
            classes = ""
            if delta:
                classes = "positive" if value > 0 else "negative" if value < 0 else ""
            formatted = f"{value:+.3f}" if delta else f"{value:.3f}"
            cells.append(
                f'<div><span>{esc(metric)}</span><strong class="{classes}">'
                f"{formatted}</strong></div>"
            )
        return "".join(cells)

    apollo = metric_cells(comparison["apollo_metrics"])
    baseline = metric_cells(comparison["baseline_metrics"])
    delta = metric_cells(comparison["delta"], delta=True)
    return f"""<section class=domain-section data-section=baseline>
  <header class=section-head><div><span class=section-kicker>CONTROL COMPARISON</span>
    <h3>AlphaApollo vs VC-only baseline</h3>
    <p>Same dataset, phenotype, candidate set, STATE checkpoint, and evaluator revision.</p>
    </div><b>MATCHED CONTROL</b></header>
  <div class=bio-baseline-grid>
    <article class=bio-baseline-card><span>ALPHAAPOLLO ACCEPTED HEAD</span>
      <b>{esc(comparison["apollo_strategy_id"])}</b>
      <div class=bio-baseline-metrics>{apollo}</div></article>
    <article class=bio-baseline-card><span>VC-ONLY BASELINE</span>
      <b>{esc(comparison["method"])} · {esc(comparison["run_id"])}</b>
      <div class=bio-baseline-metrics>{baseline}</div></article>
    <article class="bio-baseline-card delta"><span>ALPHAAPOLLO − BASELINE</span>
      <b>Measured metric delta</b><div class=bio-baseline-metrics>{delta}</div></article>
  </div>
  <p class=bio-baseline-note>Positive values favor AlphaApollo; negative values favor VC-Ridge; zero
    means no measured difference on this run.</p>
</section>"""


def _bio_ml_task_brief(view: dict, matrix_profiles: dict) -> str:
    """Describe the recorded BIO objective in compact ML vocabulary."""

    task = view["task_detail"]
    provenance = view["provenance"]
    profile = next(iter(matrix_profiles.values()), {})
    cells = profile.get("source_cell_count", "—")
    features = profile.get("source_feature_count", "—")
    budget = next(
        (
            metric.split("=", 1)[1]
            for metric in task["metrics"]
            if metric.startswith("Recall@Budget=")
        ),
        "the fixed budget",
    )
    fdr = next(
        (metric.split("=", 1)[1] for metric in task["metrics"] if metric.startswith("Recall@FDR=")),
        "the fixed threshold",
    )
    phenotype = str(task["phenotype"]).removeprefix("HALLMARK_").replace("_", " ")
    labels = "hidden" if not provenance["hidden_labels_visible_to_agent"] else "visible"
    return f"""<div class="bio-task-brief bio-task-brief-overview">
  <div class=bio-task-intro><h4>LABEL-EFFICIENT GENE RANKING</h4>
  <p>Learn a ranking of <b>{task["candidate_count"]} gene perturbations</b> that places true
    regulators of <b>{esc(phenotype)}</b> inside a fixed experimental budget.</p></div>
  <dl>
    <div><dt>INPUT</dt><dd>Candidate gene + basal K562 cell state</dd></div>
    <div><dt>SIMULATOR</dt><dd>STATE predicts a {cells} × {features} cell–feature matrix
      per gene</dd></div>
    <div><dt>OUTPUT</dt><dd>Complete ranking; top {esc(budget)} advances to validation</dd></div>
    <div><dt>FEEDBACK</dt><dd>Aggregate Recall@Budget / Recall@FDR≤{esc(fdr)};
      hit labels {labels}</dd></div>
  </dl>
  <div class=bio-task-loop><span>LLM RE-RANK</span><i>→</i><span>VC EVIDENCE</span><i>→</i>
    <span>SCORE</span><i>→</i><span>KEEP / ROLLBACK</span></div>
  <aside><b>APPLICATION VALUE</b><span>Allocate scarce wet-lab assays to likely pathway
    regulators first, while keeping model evidence and every ranking revision
    auditable.</span></aside>
</div>"""


def bio_step_replay(view: dict) -> str:
    """Animate recorded BIO rounds beside their model/tool/evaluator trajectory."""

    recorded_effects: dict[str, float] = {}
    for one in view["rounds"]:
        for call in one["tool_evidence"]:
            for item in (*call.get("proposal_effects", ()), *call.get("top_effects", ())):
                recorded_effects[str(item["gene"])] = float(item["effect"])
    matrix_view = view.get("response_matrix_view", {})
    matrix_profiles = matrix_view.get("profiles", {}) if matrix_view.get("available") else {}
    locus_view = view.get("gene_locus_view", {})
    gene_loci = locus_view.get("loci", {}) if locus_view.get("available") else {}
    rounds = []
    for one in view["rounds"]:
        call = one["tool_evidence"][0] if one["tool_evidence"] else None
        proposal_effects = [
            {"gene": gene, "effect": recorded_effects[gene]}
            for gene in one["ranking_top10"]
            if gene in recorded_effects
        ]
        rounds.append(
            {
                "round": one["round"],
                "status": one["status"],
                "strategy": one["strategy_id"],
                "proposal": one.get("rationale") or one["reason"],
                "genes": one["ranking_top10"],
                "metrics": one["metrics"],
                "cumulative": one["cumulative"],
                "tool": call["tool"] if call else None,
                "queried": len(call["queried_candidates"]) if call else 0,
                "effects": call["top_effects"] if call else [],
                "proposal_effects": proposal_effects,
                "artifacts": len(call["artifact_refs"]) if call else 0,
                "decision": one["reason"],
                "response_profile": matrix_profiles.get(one["ranking_top10"][0])
                if one["ranking_top10"]
                else None,
                "gene_locus": gene_loci.get(one["ranking_top10"][0])
                if one["ranking_top10"]
                else None,
            }
        )
    comparison = view.get("baseline_comparison")
    baseline_budget = (
        float(comparison["baseline_metrics"]["recall_at_budget"])
        if comparison is not None
        else None
    )
    payload = json.dumps(
        {"rounds": rounds, "baseline_recall_at_budget": baseline_budget},
        separators=(",", ":"),
    ).replace("<", "\\u003c")
    gene_labels = "".join(f"<span data-bio-gene={index}>—</span>" for index in range(5))
    timeline = "".join(
        f'<button type=button class="{esc(one["status"])}" data-bio-frame={index}>'
        f"{'S' if one['round'] == 0 else one['round']}</button>"
        for index, one in enumerate(rounds)
    )
    baseline = (
        f"""<div class=bio-replay-baseline><span>VC-ONLY BASELINE</span>
      <strong>{baseline_budget:.3f}</strong>
      <b data-bio-field=baselineDelta>AlphaApollo ±0.000</b></div>"""
        if baseline_budget is not None
        else ""
    )
    return f"""<section class=bio-live data-bio-replay data-bio-replay-shell>
  <div class=bio-live-controls><div class=bio-run-chip>STATE · GENE RANKING EVOLUTION</div>
    <div class=bio-play-controls><button type=button data-bio-previous>←</button>
      <button type=button data-bio-play>▶ PLAY</button>
      <button type=button data-bio-next>→</button></div></div>
  <div class=bio-live-grid><article class=bio-replay-media>
    <header><b>LIVE VIRTUAL CELL RESPONSE</b>
      <span>Gene perturbation → predicted pathway response</span></header>
    <div class=bio-replay-scrubber><div><span>EVOLUTION SCRUBBER</span>
      <b data-bio-field=scrub>SEED / {len(rounds) - 1:02d}</b></div>
      <input class=bio-slider data-bio-slider type=range min=0 value=0
        aria-label="Choose AlphaApollo BIO round">
      <div class=bio-replay-timeline>{timeline}</div></div>
    <div class=bio-replay-stage>
      <div class=bio-scene-note>LOCUS SCHEMATIC · MATRIX FROM RAW STATE OUTPUT</div>
      <div class=bio-cell-story>
        <article class=bio-perturb-panel data-bio-perturb-panel>
          <span>01 · PERTURB</span>
          <svg class=bio-gene-locus viewBox="0 0 220 132" role=img
            aria-label="Schematic gene-level STATE perturbation locus; not to scale">
            <text class=locus-caption x=110 y=16 text-anchor=middle>CURRENT TOP-RANKED GENE</text>
            <path class=locus-bracket d="M35 27 V34 H185 V27"/>
            <path class=locus-target d="M110 34 V45 M105 40 L110 45 L115 40"/>
            <text class=locus-end data-bio-field=locusLeft x=10 y=65>5′</text>
            <text class=locus-end data-bio-field=locusRight x=201 y=65>3′</text>
            <path class=locus-intron d="M25 59 H199"/>
            <g class=locus-direction data-bio-locus-direction><path d="M58 55 L64 59 L58 63"/>
              <path d="M101 55 L107 59 L101 63"/><path d="M148 55 L154 59 L148 63"/></g>
            <g class=locus-exons data-bio-locus-exons></g>
            <text class=locus-note data-bio-field=locusCoordinate x=110 y=84 text-anchor=middle>
              ENSEMBL LOCUS UNAVAILABLE</text>
            <text class=locus-effect-label x=25 y=105>PREDICTED PATHWAY Δ</text>
            <path class=locus-effect-axis d="M25 115 H195 M110 110 V120"/>
            <rect class=locus-effect data-bio-locus-effect x=110 y=112 width=0 height=6 rx=2/>
          </svg>
          <strong data-bio-field=perturbGene>—</strong>
          <b class=bio-response-level data-bio-field=perturbLevel>RELATIVE EFFECT —</b>
          <p>top-ranked gene-level in-silico perturbation</p></article>
        <div class=bio-story-arrow><i></i><span>STATE</span></div>
        <article class=bio-cell-panel data-bio-cell-response><span>02 · VIRTUAL CELL</span>
          <div class=bio-matrix-head><b>RAW VC RESPONSE MATRIX</b>
            <i data-bio-field=matrixDirection>Δ VS CONTROL</i></div>
          <div class=bio-response-matrix data-bio-response-matrix
            aria-label="Raw STATE predicted-cell response matrix">
            {"".join("<i></i>" for _ in range(8 * 12))}</div>
          <div class=bio-matrix-axis><span>8 PREDICTED CELLS</span>
            <span>12 TOP STATE FEATURES</span></div>
          <b class=bio-response-level data-bio-field=cellActivity>RAW MATRIX —</b>
          <p data-bio-field=matrixDetail>response matrix unavailable</p></article>
        <div class=bio-story-arrow><i></i><span>READOUT</span></div>
        <article class=bio-response-panel data-bio-pathway-response>
          <span>03 · PATHWAY RESPONSE</span>
          <small>{esc(view["system"])}</small>
          <strong data-bio-field=effect>—</strong>
          <p data-bio-field=direction>no recorded effect</p>
          <div class=bio-pathway-pulse aria-label="Animated pathway activity">
            <i></i><i></i><i></i><i></i><i></i><i></i></div>
          <div class=bio-effect-track><i></i><b data-bio-effect-bar></b></div>
          <div class=bio-effect-axis><span>−</span><span>0</span><span>+</span></div></article>
      </div>
      <div class=bio-proposal-strip><b>ACTIVE PROPOSAL</b>{gene_labels}</div>
    </div>
    <footer class=bio-canvas-footer><span>CALIBRATED PREDICTED MEAN DIFFERENCE</span>
      <span>RECORDED STATE EVIDENCE · LABEL-FREE</span></footer>
  </article><aside class=bio-live-stats>
    <div class=bio-round-readout><div><strong data-bio-field=round>SEED</strong>
      <span> / <b data-bio-field=total>05</b> ROUNDS</span></div>
      <span class=bio-live-status data-bio-field=status>ACCEPTED</span></div>
    <div class=bio-primary-score><span>RECALL @ FIXED PROPOSAL BUDGET</span>
      <strong data-bio-field=score>0.000</strong>
      <b><span data-bio-field=delta>—</span> change this round ·
        <span data-bio-field=best>0.000</span> best</b></div>
    {baseline}
    <div class=bio-live-metrics>
      <div><span>Recall @ FDR</span><b data-bio-field=fdr>0.000</b></div>
      <div><span>STATE calls</span><b data-bio-field=calls>0</b></div>
      <div><span>Genes inspected</span><b data-bio-field=inspected>0</b></div>
      <div><span>Evidence artifacts</span><b data-bio-field=artifacts>0</b></div></div>
    <div class=bio-curve-head><span><i></i>Recall@Budget <i></i>Recall@FDR</span>
      <b>HIGHER IS BETTER</b></div>
    <svg data-bio-curve viewBox="0 0 420 150" role=img
      aria-label="Recall at budget and recall at FDR by BIO round"></svg>
    <article class=bio-llm-output><span>LLM OUTPUT TRAJECTORY</span>
      <b data-bio-field=strategy>VC-Ridge seed</b>
      <p data-bio-field=proposal>—</p></article>
    <div class=bio-evidence-tray>
      <article><span>STATE TOOL CALL</span><p data-bio-field=tool>Seed baseline</p></article>
      <article><span>RETURNED EVIDENCE</span>
        <p data-bio-field=evidence>No tool evidence</p></article>
      <article><span>SANDBOX DECISION</span><p data-bio-field=decision>—</p></article></div>
  </aside></div>
</section>
<script id=bio-replay-data type=application/json>{payload}</script>
<script src="/ui-assets/bio_replay.js"></script>"""


def bio_step_details(view: dict) -> str:
    """Every BIO proposal in the same expandable detail grammar as MATH."""

    cards = []
    for index, one in enumerate(view["rounds"]):
        metrics = one["metrics"]
        cumulative = one["cumulative"]
        label = "S" if one["round"] == 0 else f"R{one['round']:02d}"
        title = "VC-Ridge seed" if one["round"] == 0 else one["strategy_id"]
        stats = "".join(
            (
                _metric_stat("recall @ budget", metrics.get("recall_at_budget"), good=True),
                _metric_stat("recall @ FDR", metrics.get("recall_at_fdr")),
                _metric_stat("STATE calls", cumulative["state_calls"]),
                _metric_stat("genes inspected", cumulative["unique_candidates_inspected"]),
                _metric_stat("artifacts", cumulative["artifacts"]),
                _metric_stat("decision", one["status"], good=one["status"] == "accepted"),
            )
        )
        genes = "".join(f"<code>{esc(gene)}</code>" for gene in one["ranking_top10"])
        open_attribute = " open" if index in (0, 1, len(view["rounds"]) - 1) else ""
        cards.append(
            f"""<details class="math-step bio-step" id="bio-step-{one["round"]}"{open_attribute}>
  <summary><span class=math-step-index>{label}</span>
    <span class=math-step-title><b>{esc(title)}</b><span>{esc(one["reason"])}</span></span>
    <span class="math-step-status {esc(one["status"])}">{esc(one["status"])}</span></summary>
  <div class=math-step-body><article class=proposal-copy><h4>DETAILED PROPOSAL</h4>
    <p>{esc(one.get("rationale") or one["reason"])}</p>
    <div class=gene-list>{genes}</div></article><div class=math-stats>{stats}</div></div>
</details>"""
        )
    return f"<div class=math-steps>{''.join(cards)}</div>"


def _virtual_cell_visual(view: dict) -> str:
    """The biological input/model/output boundary, drawn without synthetic data."""
    candidate_count = view["task_detail"]["candidate_count"]
    dna_pairs = "".join(
        f'<line class=pair x1="{24 + offset}" y1="{20 + row * 12}" '
        f'x2="{118 - offset}" y2="{20 + row * 12}"/>'
        for row, offset in enumerate((0, 12, 20, 12, 0, 12))
    )
    cells = "".join(
        f'<circle class="cell cluster-{cluster}" cx="{x}" cy="{y}" r="{radius}"/>'
        for x, y, radius, cluster in (
            (22, 62, 7, "a"),
            (35, 36, 5, "a"),
            (49, 73, 6, "a"),
            (67, 48, 8, "b"),
            (80, 25, 5, "b"),
            (91, 69, 7, "b"),
            (108, 40, 6, "b"),
            (121, 79, 5, "c"),
            (133, 52, 8, "c"),
            (146, 28, 5, "c"),
        )
    )
    return f"""<div class=bio-visual-flow aria-label="Virtual Cell biological workflow">
  <article class=bio-stage>
    <svg class=dna-svg viewBox="0 0 142 104" role=img aria-label="Animated DNA helix">
      <path class="strand a" d="M24 10 C124 26 20 78 118 94"/>
      <path class="strand b" d="M118 10 C20 26 124 78 24 94"/>
      <g>{dna_pairs}</g>
    </svg>
    <h3>GENE PERTURBATIONS</h3><p>{candidate_count} frozen candidates · natural gene IDs</p>
  </article>
  <div class=bio-connector aria-hidden=true><i></i></div>
  <article class="bio-stage vc-stage">
    <span class=vc-tag>ONLY SCIENTIFIC TOOL</span>
    <div class=vc-orbit aria-label="STATE Virtual Cell model">
      <i class=vc-particle></i><i class="vc-particle second"></i><span class=vc-core>STATE</span>
    </div>
    <h3>VIRTUAL CELL</h3><p>predicts expression after each perturbation</p>
  </article>
  <div class=bio-connector aria-hidden=true><i></i></div>
  <article class=bio-stage>
    <svg class=cell-svg viewBox="0 0 164 104" role=img
      aria-label="Animated single-cell state embedding">
      <g>{cells}</g><line class=scan-line x1="0" y1="5" x2="0" y2="99"/>
    </svg>
    <h3>SINGLE-CELL RESPONSE</h3><p>predicted cell states → pathway evidence</p>
  </article>
</div>"""


def demo_overview(view: dict) -> str:
    evaluated = [one for one in view["rounds"] if one["metrics"]]
    if not evaluated:
        return ""
    runtime = view["runtime"]
    final = evaluated[-1]["cumulative"]
    accepted = [one for one in evaluated if one["status"] == "accepted"]
    best = max(one["metrics"]["recall_at_budget"] for one in evaluated)
    revision_cards = []
    for one in evaluated:
        revision_label = "seed" if one["round"] == 0 else f"r{one['round']}"
        revision_mark = "✓" if one["status"] == "accepted" else "×"
        rollback = "<span class=branch>↩ rollback</span>" if one["status"] == "rejected" else ""
        revision_cards.append(
            f'<div class="revision {esc(one["status"])}">'
            f"<span class=revision-dot>{revision_mark}</span>"
            f"<b>{revision_label}</b>"
            f"<small>{one['metrics']['recall_at_budget']:.3f}</small>"
            f"{rollback}</div>"
        )
    revisions = "".join(revision_cards)
    dag_nodes = (
        ("01", "Agent proposal", "choose and rank gene perturbations"),
        ("02", "Virtual Cell · STATE", "simulate single-cell responses"),
        ("03", "Evidence analysis", "interpret effects and revise the ranking"),
        ("04", "Sandbox evaluator", "score with hidden measured responses"),
    )
    dag = "".join(
        f"<div class=dag-node><span class=icon>{number}</span><b>{title}</b>"
        f"<small>{copy}</small></div>"
        + ("<div class=dag-arrow></div>" if index < len(dag_nodes) - 1 else "")
        for index, (number, title, copy) in enumerate(dag_nodes)
    )
    return f"""<section class=domain-section data-section=workflow>
<header class=section-head><div><span class=section-kicker>WORKFLOW</span>
  <h3>Evidence → proposal → verification</h3>
  <p>The agent calls one scientific tool, reads its result, and revises the accepted head.</p>
  </div><b>{len(evaluated) - 1}× EVOLUTION LOOP</b></header>
<div class=workflow-shell>
  {_virtual_cell_visual(view)}
  <div class=dag>{dag}</div>
  <div class=feedback-path><span>AGGREGATE FEEDBACK · ACCEPT OR ROLLBACK ·
  NEXT REVISION</span></div>
</div>
<div class=evolve-grid>
  <div class=revision-map><h3>Revision graph · Recall@Budget</h3>
    <div class=revision-track>{revisions}</div>
    <p class=foot>Rejected branches remain auditable; they never replace the accepted head.</p>
  </div>
  <div class=run-summary><h3>Run telemetry</h3><div class=summary-kpis>
    <div><b>{best:.3f}</b><span>best recall</span></div>
    <div><b>{len(accepted)}</b><span>accepted revisions</span></div>
    <div><b>{final["state_calls"]}</b><span>STATE calls</span></div>
    <div><b>{final["artifacts"]}</b><span>evidence artifacts</span></div>
  </div><div class=head-chip><span>ACCEPTED HEAD</span>
  <b class=mono>{esc(runtime["accepted_head"])}</b></div>
  <p class=foot>{esc(runtime["agent"])} · {esc(runtime["model"])} ·
    {esc(", ".join(runtime["allowed_tools"]))}</p></div>
</div></section>"""
