export type GraphNode = Record<string, unknown> & {
  id: string; type: string; kind?: string; label: string; content?: unknown;
  started_at?: number; duration_sec?: number;
};
export type Edge = { source: string; target: string; kind: string; derivation?: string; collapsed?: boolean; count?: number };

// Fold only recorded ownership and produced data, preserving external boundaries.
export function foldGraph(nodes: GraphNode[], edges: Edge[], folded: string[]) {
  const owners = new Map<string, string>();
  for (const group of folded) {
    const visited = new Set([group]);
    const pending = [group];
    while (pending.length) {
      const parent = pending.pop();
      for (const edge of edges) {
        if ((edge.kind === 'contains' || edge.kind === 'produces') && edge.source === parent && !visited.has(edge.target)) {
          visited.add(edge.target); owners.set(edge.target, group); pending.push(edge.target);
        }
      }
    }
  }
  const anchor = (id: string) => {
    const seen = new Set<string>();
    while (owners.has(id) && !seen.has(id)) {
      seen.add(id); id = owners.get(id)!;
    }
    return id;
  };
  const visible = nodes.filter(node => !owners.has(node.id));
  const ids = new Set(visible.map(node => node.id));
  const boundaries = new Map<string, Edge>();
  for (const edge of edges) {
    const source = anchor(edge.source), target = anchor(edge.target);
    if (source === target || !ids.has(source) || !ids.has(target)) continue;
    const key = JSON.stringify([source, target, edge.kind, edge.derivation ?? "recorded"]);
    const previous = boundaries.get(key);
    boundaries.set(key, { ...edge, source, target,
      collapsed: source !== edge.source || target !== edge.target || previous?.collapsed,
      count: (previous?.count ?? 0) + 1 });
  }
  return { nodes: visible, edges: [...boundaries.values()], anchor };
}
