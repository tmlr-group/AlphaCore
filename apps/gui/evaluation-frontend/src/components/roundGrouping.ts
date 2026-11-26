import type { GraphNode, Edge } from './graphView';
type Link = 'recorded' | 'protocol-derived' | 'ownership' | 'unavailable';

// Search explicit dependency edges only. Array position never creates a link.
function dependency(source: string, target: string, edges: Edge[]): Link {
  const queue: [string, boolean][] = [[source, false]];
  const seen = new Set<string>();
  let derived = false;
  while (queue.length) {
    const [id, inferred] = queue.shift()!;
    const key = JSON.stringify([id, inferred]);
    if (seen.has(key)) continue;
    seen.add(key);
    if (id === target && id !== source) {
      if (!inferred) return 'recorded';
      derived = true; continue;
    }
    for (const edge of edges) {
      if (edge.source === id && ['produces', 'consumes', 'control'].includes(edge.kind)) {
        queue.push([edge.target, inferred || !!edge.derivation]);
      }
    }
  }
  return derived ? 'protocol-derived' : 'unavailable';
}

export function interactionRounds(nodes: GraphNode[], edges: Edge[]) {
  const models = nodes.filter(n => n.type === 'behavior' && n.kind === 'model_response');
  const tools = nodes.filter(n => n.type === 'behavior' && ['tool_call', 'tool_batch'].includes(n.kind ?? ''));
  const rounds = models.map(model => ({ model, tools: [] as { node: GraphNode; link: Link }[], previous: 'unavailable' as Link }));
  const ungrouped: GraphNode[] = [];
  for (const tool of tools) {
    // Match direct argument producers, not any transitive ancestor from a prior round.
    const argumentsIds = edges.filter(e => e.target === tool.id && e.kind === 'consumes').map(e => e.source);
    const candidates = models.filter(model => argumentsIds.some(id => edges.some(e => e.source === model.id && e.target === id && e.kind === 'produces')));
    const owners = candidates.length ? candidates : models.filter(model => edges.some(e => e.source === model.id && e.target === tool.id && e.kind === 'contains'));
    if (owners.length !== 1) { ungrouped.push(tool); continue; }
    const round = rounds.find(r => r.model.id === owners[0].id)!;
    const recordedArguments = argumentsIds.some(id =>
      edges.some(e => e.source === round.model.id && e.target === id && e.kind === 'produces' && !e.derivation)
      && edges.some(e => e.source === id && e.target === tool.id && e.kind === 'consumes' && !e.derivation));
    const link: Link = !candidates.length ? 'ownership' : recordedArguments ? 'recorded' : 'protocol-derived';
    round.tools.push({ node: tool, link });
  }
  rounds.forEach((round, i) => {
    if (!i) return;
    const previous = rounds[i - 1];
    const sources = previous.tools.length ? previous.tools.map(t => t.node) : [previous.model];
    const links = sources.map(n => dependency(n.id, round.model.id, edges));
    round.previous = links.every(link => link === 'recorded') ? 'recorded'
      : links.every(link => ['recorded', 'protocol-derived'].includes(link)) ? 'protocol-derived' : 'unavailable';
  });
  const other = nodes.filter(n => n.type === 'behavior' && n.id !== 'workflow'
    && !['model_response', 'model_request', 'tool_call', 'tool_batch', 'tool_result', 'message'].includes(n.kind ?? ''));
  return { rounds, ungrouped, other };
}
