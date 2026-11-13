import type { GraphNode, Edge } from './graphView';
import { canvasLayout } from './workflowCanvas.ts';

// The tree projects recorded ownership only. It is not a data-flow or time order.
export function callTree(nodes: GraphNode[], edges: Edge[]) {
  const actions = canvasLayout(nodes, edges, 1).nodes;
  const visible = [...nodes.filter(n => n.id === 'workflow'), ...actions];
  const ids = new Set(visible.map(n => n.id));
  const parents = new Map<string, string>();
  const unknown = new Map<string, string>();
  for (const node of visible) {
    if (node.id === 'workflow') continue;
    const owners = new Set(edges.filter(e => e.kind === 'contains' && !e.derivation
      && e.target === node.id && ids.has(e.source)).map(e => e.source));
    if (owners.size === 1) parents.set(node.id, [...owners][0]);
    else unknown.set(node.id, owners.size ? 'Multiple recorded owners' : 'Recorded ownership Unknown');
  }
  for (const node of visible) {
    const path: string[] = [];
    let id = node.id;
    while (parents.has(id) && !path.includes(id)) {
      path.push(id); id = parents.get(id)!;
    }
    if (path.includes(id)) for (const member of path.slice(path.indexOf(id))) {
      parents.delete(member); unknown.set(member, 'Ownership cycle - parent Unknown');
    }
  }
  return { nodes: visible, parents, unknown };
}
