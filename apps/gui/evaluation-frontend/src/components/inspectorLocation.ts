import type { Edge, GraphNode } from './graphView';

export type Attempt = Record<string, unknown>;
export const inspectorViews = ['tree', 'evidence', 'rounds', 'timeline'];

export function attemptParams(attempt: Attempt): URLSearchParams {
  const params = new URLSearchParams();
  for (const [field, key] of [['task_id', 'wf_task'], ['sample_index', 'wf_sample'],
    ['attempt_id', 'wf_attempt'], ['execution_id', 'wf_execution']]) {
    params.set(key, String(attempt[field] ?? (field === 'sample_index' ? 0 : '')));
  }
  return params;
}

export function locateAttempt(attempts: Attempt[], params: URLSearchParams): number {
  if (!params.has('wf_task')) return 0;
  const fields = ['wf_task', 'wf_sample', 'wf_attempt', 'wf_execution'];
  if (fields.some(key => !params.has(key))) return -1;
  const matches = attempts.flatMap((attempt, i) =>
    fields.every(key => attemptParams(attempt).get(key) === params.get(key)) ? [i] : []);
  return matches.length === 1 ? matches[0] : -1;
}

export function searchNodes(nodes: GraphNode[], query: string, kind: string, edges: Edge[] = []) {
  const term = query.trim().toLocaleLowerCase();
  return nodes.filter(node => (!kind || node.kind === kind) &&
    (!term || JSON.stringify([node.id, node.label, node.content, node.source,
      node.status, node.agent_id, node.sender, node.recipient,
      ...edges.filter(edge => edge.source === node.id || edge.target === node.id)
        .map(edge => nodes.find(n => n.id === (edge.source === node.id ? edge.target : edge.source)))
        .filter(n => n?.type === 'data').map(n => n?.content)]).toLocaleLowerCase().includes(term)));
}
