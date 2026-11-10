import type { GraphNode, Edge } from './graphView';
import { interactionRounds } from './interactionRounds.ts';

export const NODE_WIDTH = 164;
export const NODE_HEIGHT = 82;
export const GROUP_WIDTH = 440;
export type Point = { x: number; y: number };
export type CanvasLink = { source: string; target: string; derived: boolean; collapsed: boolean };

// Collapse only explicit data/control paths through hidden payloads and transport
// events. Stop at each visible action; never bridge through ownership or a root.
export function canvasLinks(nodes: GraphNode[], edges: Edge[], visible: Set<string>): CanvasLink[] {
  const hidden = new Set(nodes.filter(n => !visible.has(n.id) && n.id !== 'workflow'
    && (n.type === 'data' || ['model_request', 'tool_result', 'message'].includes(n.kind ?? ''))).map(n => n.id));
  const outgoing = new Map<string, Edge[]>();
  for (const edge of edges) if (['produces', 'consumes', 'control'].includes(edge.kind)) {
    outgoing.set(edge.source, [...(outgoing.get(edge.source) ?? []), edge]);
  }
  const links = new Map<string, CanvasLink>();
  for (const source of visible) {
    const pending = [{ id: source, derived: false, depth: 0 }];
    const seen = new Set<string>();
    while (pending.length) {
      const current = pending.pop()!;
      const visit = JSON.stringify([current.id, current.derived]);
      if (seen.has(visit)) continue;
      seen.add(visit);
      for (const edge of outgoing.get(current.id) ?? []) {
        if (edge.target === source) continue;
        const derived = current.derived || !!edge.derivation;
        if (visible.has(edge.target)) {
          const key = JSON.stringify([source, edge.target, derived]);
          const previous = links.get(key);
          links.set(key, { source, target: edge.target, derived,
            collapsed: (previous?.collapsed ?? true) && current.depth > 0 });
        } else if (hidden.has(edge.target)) pending.push({ id: edge.target, derived, depth: current.depth + 1 });
      }
    }
  }
  return [...links.values()];
}

// Identity comes only from explicit agent IDs or unambiguous recorded ownership.
export function agentOwners(nodes: GraphNode[], edges: Edge[]) {
  const explicit = new Map(nodes.filter(n => typeof n.agent_id === 'string' && n.agent_id.trim()).map(n => [n.id, String(n.agent_id)]));
  const parents = new Map<string, string[]>();
  for (const edge of edges) if (edge.kind === 'contains') parents.set(edge.target, [...(parents.get(edge.target) ?? []), edge.source]);
  const result = new Map<string, string>();
  for (const node of nodes) {
    const found = new Set<string>(), pending = [node.id], seen = new Set<string>();
    while (pending.length) {
      const id = pending.pop()!;
      if (seen.has(id)) continue;
      seen.add(id);
      if (explicit.has(id)) found.add(explicit.get(id)!);
      else pending.push(...(parents.get(id) ?? []));
    }
    if (found.size === 1) result.set(node.id, [...found][0]);
  }
  return result;
}

// Dependency layers are a view, not an execution schedule. Cycles stay unresolved.
function dependencyColumns(nodes: GraphNode[], links: CanvasLink[]) {
  const incoming = new Map(nodes.map(n => [n.id, new Set<string>()]));
  const outgoing = new Map(nodes.map(n => [n.id, new Set<string>()]));
  for (const link of links) {
    incoming.get(link.target)!.add(link.source);
    outgoing.get(link.source)!.add(link.target);
  }
  const pending = nodes.filter(n => !incoming.get(n.id)!.size).map(n => n.id);
  const columns = new Map(nodes.map(n => [n.id, 0]));
  const placed = new Set<string>();
  for (let i = 0; i < pending.length; i++) {
    const id = pending[i]; placed.add(id);
    for (const target of outgoing.get(id)!) {
      columns.set(target, Math.max(columns.get(target)!, columns.get(id)! + 1));
      incoming.get(target)!.delete(id);
      if (!incoming.get(target)!.size) pending.push(target);
    }
  }
  return { columns, unresolved: new Set(nodes.filter(n => !placed.has(n.id)).map(n => n.id)) };
}

export function canvasLayout(nodes: GraphNode[], edges: Edge[], columns: number, grouping: 'auto' | 'rounds' | 'agents' = 'auto') {
  const { rounds, ungrouped, other } = interactionRounds(nodes, edges);
  const positions = new Map<string, Point>();
  const groups: { id: string; title: string; subtitle: string; x: number; y: number; width: number; height: number }[] = [];
  const visible: GraphNode[] = [];
  let y = 0;
  const count = Math.max(1, Math.floor(columns));
  for (let start = 0; start < rounds.length; start += count) {
    const row = rounds.slice(start, start + count);
    const heights = row.map(round => 74 + Math.max(1, round.tools.length) * 106);
    row.forEach((round, col) => {
      const x = col * (GROUP_WIDTH + 24);
      const number = start + col + 1;
      const subtitle = number === 1 ? 'Retained reply order'
        : round.previous === 'unavailable' ? 'Prior-round link unknown'
        : round.previous === 'protocol-derived' ? 'Prior-round link derived' : 'Prior-round link recorded';
      groups.push({ id: round.model.id, title: `Round ${number}`, subtitle, x, y, width: GROUP_WIDTH, height: heights[col] });
      visible.push(round.model); positions.set(round.model.id, { x: x + 24, y: y + 68 });
      round.tools.forEach(({ node }, index) => { visible.push(node); positions.set(node.id, { x: x + 252, y: y + 68 + index * 106 }); });
    });
    y += Math.max(...heights) + 24;
  }
  const extra = [...ungrouped, ...other, ...nodes.filter(n => n.id === 'output')];
  if (extra.length) {
    groups.push({ id: 'other-actions', title: 'Other retained actions & outcome', subtitle: 'Position does not assert execution order', x: 0, y,
      width: count * (GROUP_WIDTH + 24) - 24, height: 76 + Math.ceil(extra.length / (count * 2)) * 106 });
    extra.forEach((node, index) => { visible.push(node); positions.set(node.id, { x: 24 + (index % (count * 2)) * 220, y: y + 68 + Math.floor(index / (count * 2)) * 106 }); });
  }
  const ids = new Set(visible.map(n => n.id));
  const links = canvasLinks(nodes, edges, ids);
  const owners = agentOwners(nodes, edges);
  const knownAgents = [...new Set(visible.flatMap(n => owners.has(n.id) ? [owners.get(n.id)!] : []))];
  const agentLabels = new Map(knownAgents.map(agent => {
    const node = nodes.find(n => n.agent_id === agent);
    return [agent, String(node?.agent_label ?? node?.agent_name ?? agent)];
  }));
  const mode = grouping !== 'rounds' && (knownAgents.length > 1 || (grouping === 'agents' && knownAgents.length > 0)) ? 'agents' : 'rounds';
  const unknownInputs = new Set<string>();
  const aggregates = new Map<string, number>();
  if (mode === 'agents') {
    groups.length = 0;
    const { columns: layers, unresolved } = dependencyColumns(visible, links);
    for (const node of visible) {
      const receives = new Set(links.filter(l => l.target === node.id)
        .filter(l => visible.find(n => n.id === l.source)?.kind === 'message_receive').map(l => l.source));
      if (node.kind === 'model_response' && receives.size > 1) aggregates.set(node.id, receives.size);
      const hasInput = links.some(l => l.target === node.id) || edges.some(e => e.target === node.id
        && e.source !== 'workflow' && ['consumes', 'control', 'produces'].includes(e.kind));
      if (!hasInput || unresolved.has(node.id)) unknownInputs.add(node.id);
    }
    const laneKeys: (string | undefined)[] = [...knownAgents];
    if (visible.some(n => !owners.has(n.id))) laneKeys.push(undefined);
    const width = Math.max(GROUP_WIDTH, (Math.max(...layers.values(), 0) + 1) * 220 + 48);
    let laneY = 0;
    laneKeys.forEach(agent => {
      const usedRows = new Map<number, number>();
      for (const node of visible.filter(n => owners.get(n.id) === agent)) {
        const col = unresolved.has(node.id) ? 0 : layers.get(node.id)!;
        const row = usedRows.get(col) ?? 0;
        positions.set(node.id, { x: 24 + col * 220, y: laneY + 64 + row * 106 });
        usedRows.set(col, row + 1);
      }
      const height = 64 + Math.max(1, ...usedRows.values()) * 106;
      groups.push({ id: agent ? 'agent:' + agent : 'agent:unknown',
        title: agent ? 'Agent - ' + agentLabels.get(agent) : 'Unassigned / outcome',
        subtitle: agent ? 'Dependency columns - parallel branches share columns - not a time axis'
          : 'Agent ownership Unknown - missing dependencies stay unconnected',
        x: 0, y: laneY, width, height });
      laneY += height + 20;
    });
  }
  return { nodes: visible, positions, groups, links, unknownInputs, aggregates, rounds: rounds.length,
    tools: rounds.reduce((sum, round) => sum + round.tools.length, 0), mode, owners, knownAgents, agentLabels,
    missing: mode === 'agents' ? unknownInputs.size : rounds.slice(1).filter(round => round.previous === 'unavailable').length,
    ungrouped: new Set(ungrouped.map(n => n.id)) };
}
