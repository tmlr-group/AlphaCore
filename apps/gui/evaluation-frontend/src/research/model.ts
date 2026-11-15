export type Source = { workspace_id?: string; run_id: string; line: number; sha256: string };
export type Dimension = { name: string; type: 'numeric' | 'boolean' | 'categorical' | 'text'; description: string; min?: number; max?: number; categories?: string[] };
export type Rubric = { id?: string; name: string; version: string; dimensions: Dimension[] };
export type Value = { state: 'present'; value: string | number | boolean } | { state: 'missing' } | { state: 'error'; error: string };
export type Review = { reviewer: string; authority: 'human' | 'judge' | 'custom'; values: Record<string, Value>; comment: string; anchor: null | { field: string; start: number; end: number; quote: string }; correction: string | null };
export type Observation = { source: Source; task_id: string; sample_index: number; attempt_id: string | null; official_score: { score: number | null; correct: boolean | null; score_status: string | null } };
export type Evidence = { asset_provenance?: unknown; payload_coverage?: string } & Observation & { problem: string; raw_output: string; predicted: unknown; request_messages: unknown[]; trajectory: Record<string, unknown>[]; wall_time_sec: number | null };
export type Queue = { id: string; name: string; rubric_id: string; total: number; completed: number };
export type QueueItem = { queue: Queue; position: number; revision: number; source_state: string; evidence: Evidence; rubric: Rubric; draft: Review | null; accepted: { id: string; review: Review } | null };
export type Case = { id: string; version: number; name: string; problem: string; scorer_name: string; source: Source | null; review_id: string | null; archived: boolean; attachments: Record<string, string> };
export type Frozen = { id: string; name: string; cases: Case[] };

export const defaultRubric: Rubric = { name: 'Failure inspection', version: '1', dimensions: [
  { name: 'effect', type: 'numeric', description: 'Signed effect of this interaction', min: -5, max: 5 },
  { name: 'valid', type: 'boolean', description: 'The comparison or action is valid' },
  { name: 'failure', type: 'categorical', description: 'Observed failure class', categories: ['tool', 'reasoning', 'runtime', 'none'] },
  { name: 'notes', type: 'text', description: 'Evidence and review notes' },
] };

export function emptyReview(rubric: Rubric): Review {
  return { reviewer: '', authority: 'human', values: Object.fromEntries(rubric.dimensions.map(d => [d.name, { state: 'missing' }])), comment: '', anchor: null, correction: null };
}

export function textAnchor(value: string, start: number, end: number) {
  // Textareas normalize CRLF/CR to LF; their selection offsets use UTF-16.
  const offsets = [0];
  for (let source = 0; source < value.length;) {
    if (value[source] === '\r' && value[source + 1] === '\n') source += 2;
    else source += 1;
    offsets.push(source);
  }
  if (start < 0 || end <= start || end >= offsets.length) return null;
  const from = offsets[start], to = offsets[end];
  return { field: 'raw_output', start: Array.from(value.slice(0, from)).length, end: Array.from(value.slice(0, to)).length, quote: value.slice(from, to) };
}

// A sequence edge records ordering. Only a unique exact call/result identity
// produces a call_return edge; timing and consumption are not inferred.
export function sequenceGraph(steps: Record<string, unknown>[]) {
  const nodes = steps.map((step, index) => ({ id: String(index), label: `${index + 1} · ${String(step.role ?? step.type ?? 'event')}`, step }));
  const edges = nodes.slice(1).map((node, i) => ({ source: String(i), target: node.id, kind: 'sequence' }));
  const calls = new Map<string, string[]>();
  const results = new Map<string, string[]>();
  for (const node of nodes) {
    for (const [field, target] of [['tool_calls', calls], ['tool_results', results]] as const) {
      const values = node.step[field];
      if (!Array.isArray(values)) continue;
      for (const entry of values) {
        if (typeof entry?.id !== 'string' || !entry.id) continue;
        target.set(entry.id, [...(target.get(entry.id) ?? []), node.id]);
      }
    }
  }
  for (const [id, targets] of results) {
    const origins = calls.get(id);
    if (origins?.length === 1 && targets.length === 1 && origins[0] !== targets[0]) {
      edges.push({ source: origins[0], target: targets[0], kind: 'call_return' });
    }
  }
  return { nodes, edges };
}
