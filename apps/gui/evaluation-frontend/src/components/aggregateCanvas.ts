import type { GraphNode } from './graphView';
import type { CanvasLink } from './workflowCanvas.ts';
import { canvasLayout } from './workflowCanvas.ts';

type Layout = ReturnType<typeof canvasLayout>;
export type AggregateLink = CanvasLink & { count?: number };
export function aggregateCanvas(base: Layout) {
  const buckets = new Map<string, GraphNode[]>();
  for (const node of base.nodes) {
    const owner = base.owners.get(node.id);
    // Unknown actors and payloads never merge by their label alone.
    const key = base.mode === 'agents' && owner && ['model_response', 'tool_call', 'tool_batch'].includes(node.kind ?? '')
      ? JSON.stringify([owner, node.kind, node.label]) : node.id;
    buckets.set(key, [...(buckets.get(key) ?? []), node]);
  }
  const members = new Map<string, string[]>(), anchors = new Map<string, string>();
  const nodes: GraphNode[] = [], positions = new Map(base.positions), owners = new Map(base.owners);
  const unknownInputs = new Set<string>();
  let index = 0;
  for (const items of buckets.values()) {
    const first = items[0];
    const id = items.length === 1 ? first.id : 'aggregate-operation:' + index++;
    members.set(id, items.map(n => n.id));
    for (const item of items) anchors.set(item.id, id);
    nodes.push(items.length === 1 ? first : { id, type: 'behavior', kind: first.kind, label: first.label });
    if (base.owners.has(first.id)) owners.set(id, base.owners.get(first.id)!);
    positions.set(id, base.positions.get(first.id)!);
    if (items.some(n => base.unknownInputs.has(n.id))) unknownInputs.add(id);
  }
  const projected = new Map<string, AggregateLink>();
  for (const link of base.links) {
    const source = anchors.get(link.source)!, target = anchors.get(link.target)!;
    const key = JSON.stringify([source, target, link.derived]);
    const prior = projected.get(key);
    // Retain internal/cycle edges and recorded/derived evidence independently.
    projected.set(key, { ...link, source, target, collapsed: (prior?.collapsed ?? true) && link.collapsed, count: (prior?.count ?? 0) + 1 });
  }
  return { ...base, nodes, positions, owners, unknownInputs, aggregates: new Map([...base.aggregates].filter(([id]) => anchors.get(id) === id)),
    links: [...projected.values()], members, anchors };
}
