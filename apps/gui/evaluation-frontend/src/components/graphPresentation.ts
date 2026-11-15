import type { GraphNode, Edge } from './graphView';

const gapLabels: Record<string, string> = {
  native_zero_usage_unavailable: 'Per-call token usage unavailable',
  verified_environment_snapshot_unavailable: 'Verified filesystem snapshot unavailable',
  verifier_duration_unavailable: 'Separate verification duration unavailable',
  request_context_protocol_derived_not_individually_captured: 'Request context reconstructed from protocol; individual requests were not captured',
  tool_result_without_unambiguous_call_id: 'Tool result cannot be linked to a unique call',
  provider_responses_not_retained_in_native_history: 'Some provider responses are absent from native history',
  terminal_feedback_is_batch_scoped: 'Terminal feedback belongs to a command batch',
};

export function evidenceGaps(diagnostics: string[]) {
  const counts = new Map<string, number>();
  for (const code of diagnostics) counts.set(code, (counts.get(code) ?? 0) + 1);
  return [...counts].map(([code, count]) => ({ code, count, label: gapLabels[code] ?? code }));
}

// Resolve only explicit data edges, never adjacent messages or ownership alone.
export function toolEvidence(node: GraphNode, nodes: GraphNode[], edges: Edge[]) {
  const inputs = new Set(edges.filter(e => e.target === node.id && e.kind === 'consumes').map(e => e.source));
  const outputs = new Set(edges.filter(e => e.source === node.id && e.kind === 'produces').map(e => e.target));
  return {
    inputs: nodes.filter(n => n.type === 'data' && inputs.has(n.id)),
    outputs: nodes.filter(n => n.type === 'data' && outputs.has(n.id)),
    derived: edges.some(e => e.target === node.id && e.kind === 'consumes' && e.derivation),
  };
}

export function nodeTitles(nodes: GraphNode[], edges: Edge[]) {
  const titles = new Map<string, string>();
  const ordinals = new Map<string, number>();
  const counts = new Map<string, number>();
  for (const node of nodes) {
    const kind = node.kind ?? node.type;
    const counter = `${node.type}:${kind}`;
    const number = (counts.get(counter) ?? 0) + 1; counts.set(counter, number); ordinals.set(node.id, number);
    const known: Record<string, string> = {
      workflow: 'Workflow execution', input: 'Task instructions', output: 'Final answer / score',
      model_response: `Model reply #${number}`, model_request: `Model request #${number}`,
      tool_call: `Tool: ${node.label} #${number}`, tool_batch: `Command batch #${number}`,
      verification: 'Run task verification', verification_feedback: 'Verification log',
      verification_reward: 'Verification score', environment_reference: 'Runtime (snapshot unknown)',
      request_message: `Context message #${number}`, control_event: 'Agent stop event',
      control_observation: 'Stop feedback', tool_result: `Tool feedback #${number}`,
    };
    titles.set(node.id, known[kind] ?? (node.label === 'Output' ? 'Recorded data' : node.label));
  }
  for (const node of nodes.filter(n => n.type === 'data')) {
    const consumers = nodes.filter(n => n.kind === 'tool_call' && edges.some(e => e.source === node.id && e.target === n.id && e.kind === 'consumes'));
    const producers = nodes.filter(n => edges.some(e => e.source === n.id && e.target === node.id && e.kind === 'produces'));
    if (consumers.length === 1) {
      const tool = consumers[0]; titles.set(node.id, `${tool.label} arguments #${ordinals.get(tool.id)}`);
    } else if (producers.length === 1) {
      const owner = producers[0];
      if (owner.kind === 'tool_call') titles.set(node.id, `${owner.label} return #${ordinals.get(owner.id)}`);
      else if (owner.kind === 'model_response') titles.set(node.id, `${node.kind === 'reasoning' ? 'Reasoning' : 'Reply text'} #${ordinals.get(owner.id)}`);
    }
  }
  return titles;
}
