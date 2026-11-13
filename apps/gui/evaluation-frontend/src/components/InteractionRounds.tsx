import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { Button, Space, Switch, Tag, Typography } from 'antd';
import type { GraphNode, Edge } from './graphView';
import { canvasLayout, GROUP_WIDTH, NODE_HEIGHT, NODE_WIDTH } from './workflowCanvas';
import { aggregateCanvas } from './aggregateCanvas';
import type { Point } from './workflowCanvas';

type Drag = { id: string | null; x: number; y: number; origin: Point; moved: boolean };

export default function InteractionRounds({ nodes, edges, titles, selected, onSelect, onSelectGroup }: {
  nodes: GraphNode[]; edges: Edge[]; titles: Map<string, string>; selected: string; onSelect: (id: string) => void; onSelectGroup: (ids: string[]) => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const [columns, setColumns] = useState(3);
  const [grouping, setGrouping] = useState<'auto' | 'rounds' | 'agents'>('auto');
  const [view, setView] = useState({ x: 16, y: 24, zoom: 1 });
  const [offsets, setOffsets] = useState<Record<string, Point>>({});
  const id = useId().replaceAll(':', '');
  const baseLayout = useMemo(() => canvasLayout(nodes, edges, columns, grouping), [nodes, edges, columns, grouping]);
  const compact = useMemo(() => aggregateCanvas(baseLayout), [baseLayout]);
  const [aggregated, setAggregated] = useState(false);
  const layout = aggregated ? compact : baseLayout;
  const selectedNode = aggregated ? compact.anchors.get(selected) ?? selected : selected;
  const select = (id: string) => {
    const members = aggregated ? compact.members.get(id) ?? [id] : [id];
    if (members.length > 1) onSelectGroup(members); else onSelect(members[0]);
  };
  const canvasHeight = layout.mode === 'agents' ? 840 : 640;
  const point = (nodeId: string) => {
    const base = layout.positions.get(nodeId)!;
    const offset = offsets[nodeId] ?? { x: 0, y: 0 };
    return { x: base.x + offset.x, y: base.y + offset.y };
  };
  useEffect(() => {
    const element = host.current;
    if (!element) return;
    let width = 0;
    const observer = new ResizeObserver(([entry]) => {
      const next = entry.contentRect.width;
      if (Math.abs(next - width) < 1) return;
      const previousWidth = width;
      width = next;
      const count = next >= 1360 ? 3 : next >= 900 ? 2 : 1;
      setColumns(count);
      // Drawer scrollbar changes must not reset the user's canvas position.
      if (!previousWidth || Math.abs(next - previousWidth) > 40) setView({ x: 16, y: 24, zoom: layout.mode === 'agents' ? Math.min(1, (next - 32) / Math.max(...layout.groups.map(g => g.width)), (canvasHeight - 40) / Math.max(...layout.groups.map(g => g.y + g.height))) : Math.min(1, Math.max(.2, (next - 32) / (count * (GROUP_WIDTH + 24) - 24))) });
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [layout, canvasHeight]);
  const zoomTo = (zoom: number) => {
    const next = Math.max(.2, Math.min(2, zoom));
    const cx = (host.current?.clientWidth ?? 800) / 2, cy = canvasHeight / 2;
    setView(v => ({ x: cx - (cx - v.x) * next / v.zoom, y: cy - (cy - v.y) * next / v.zoom, zoom: next }));
  };
  const fit = (reset = false) => {
    if (reset) setOffsets({});
    const bounds = [...layout.groups.map(g => ({ x: g.x, y: g.y, w: g.width, h: g.height })),
      ...layout.nodes.map(n => ({ ...(reset ? layout.positions.get(n.id)! : point(n.id)), w: NODE_WIDTH, h: NODE_HEIGHT }))];
    if (!bounds.length) return;
    const left = Math.min(...bounds.map(b => b.x)), top = Math.min(...bounds.map(b => b.y));
    const width = Math.max(...bounds.map(b => b.x + b.w)) - left;
    const height = Math.max(...bounds.map(b => b.y + b.h)) - top;
    const vw = host.current?.clientWidth ?? 800;
    const zoom = Math.max(.1, Math.min(1, (vw - 40) / width, (canvasHeight - 40) / height));
    setView({ x: (vw - width * zoom) / 2 - left * zoom, y: (canvasHeight - height * zoom) / 2 - top * zoom, zoom });
  };
  return <Space direction="vertical" size="small" style={{ width: '100%' }} data-testid="interaction-rounds">
    <Space wrap>
      <Tag color="purple">{layout.rounds} replies</Tag>{layout.mode === 'agents' && <Tag color="blue">{layout.knownAgents.length} agent lanes</Tag>}<Tag color="cyan">{layout.tools} linked tools</Tag>
      {layout.missing > 0 && <Tag color="orange">{layout.missing} {layout.mode === 'agents' ? (layout.missing === 1 ? 'dependency Unknown' : 'dependencies Unknown') : 'cross-round links unknown'}</Tag>}
      {nodes.filter(n => ['input', 'workflow'].includes(n.id)).map(n => <Button key={n.id} data-node-id={n.id} onClick={() => onSelect(n.id)}>{titles.get(n.id) ?? n.label}</Button>)}
    </Space>
    <Typography.Text type="secondary">{aggregated ? 'Repeated operations share a node; cycles show structure, not execution order.' : layout.mode === 'agents' ? 'Columns follow known dependencies: send, child agent work, return, aggregate. Parallel branches share columns; this is not a time axis.' : 'Groups use retained reply order, not elapsed time.'} Solid links follow recorded evidence; dashed links include protocol derivation. Unknown links are left unconnected.</Typography.Text>
    {selected && !layout.nodes.some(n => n.id === selectedNode) && <Typography.Text type="secondary" data-testid="canvas-selection-outside">
      Selected event is outside this action canvas. Open Full evidence graph for its original record; no equivalent action is guessed.
    </Typography.Text>}
    {aggregated && <Typography.Text type="secondary" data-testid="aggregate-explanation">
      Structure summary: repeated calls share a node and may form cycles. Links summarize individual dependencies;
      they do not imply every member connects to every other member. Select a group to inspect its calls. Timing remains in the timeline.
    </Typography.Text>}
    <div ref={host} style={{ border: '1px solid #cbd5e1', borderRadius: 12, overflow: 'hidden', minWidth: 0, background: '#f5f7fb' }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8, padding: 12, borderBottom: '1px solid #e2e8f0', background: '#fff' }}>
        <Button type={layout.mode === 'rounds' ? 'primary' : 'default'} onClick={() => { setGrouping('rounds'); setAggregated(false); }}>By round</Button>
        <Button type={layout.mode === 'agents' ? 'primary' : 'default'} disabled={!layout.knownAgents.length} title={!layout.knownAgents.length ? 'No explicit agent identity in this evidence' : 'Group by recorded agent identity'} onClick={() => { setGrouping('agents'); setAggregated(false); }}>By agent</Button>
        <Switch aria-label="Aggregate repeated operations" checked={aggregated}
          disabled={compact.nodes.length === baseLayout.nodes.length}
          title="Merge repeated operations only within a recorded agent identity"
          checkedChildren="Aggregated" unCheckedChildren="Each operation"
          onChange={value => { setAggregated(value); setOffsets({}); }} />
        <Button aria-label="Canvas zoom out"  onClick={() => zoomTo(view.zoom - .15)}>−</Button>
        <span data-testid="canvas-zoom" style={{ minWidth: 44, textAlign: 'center' }}>{Math.round(view.zoom * 100)}%</span>
        <Button aria-label="Canvas zoom in" onClick={() => zoomTo(view.zoom + .15)}>+</Button>
        <Button onClick={() => fit()}>Fit canvas</Button>
        <Button onClick={() => fit(true)}>Reset layout</Button>
        <Typography.Text type="secondary">Drag background to pan · drag nodes to arrange · click for details</Typography.Text>
      </div>
      <svg aria-label="Workflow node canvas" data-testid="workflow-canvas" width="100%" height={canvasHeight} style={{ display: 'block', touchAction: 'none', cursor: 'grab' }}
        onPointerDown={event => {
          if (event.button !== 0) return;
          const nodeId = (event.target as Element).closest('[data-node-id]')?.getAttribute('data-node-id') ?? null;
          drag.current = { id: nodeId, x: event.clientX, y: event.clientY, origin: nodeId ? offsets[nodeId] ?? { x: 0, y: 0 } : { x: view.x, y: view.y }, moved: false };
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerMove={event => {
          const active = drag.current;
          if (!active) return;
          const dx = event.clientX - active.x, dy = event.clientY - active.y;
          if (Math.hypot(dx, dy) > 4) active.moved = true;
          if (!active.moved) return;
          if (active.id) setOffsets(previous => ({ ...previous, [active.id!]: { x: active.origin.x + dx / view.zoom, y: active.origin.y + dy / view.zoom } }));
          else setView(v => ({ ...v, x: active.origin.x + dx, y: active.origin.y + dy }));
        }}
        onPointerUp={event => {
          const active = drag.current;
          drag.current = null;
          if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
          if (active?.id && !active.moved) select(active.id);
        }}
        onPointerCancel={() => { drag.current = null; }}>
        <defs>
          <pattern id={`${id}-dots`} width={22} height={22} patternUnits="userSpaceOnUse"><circle cx={1} cy={1} r={1} fill="#cbd5e1" /></pattern>
          <marker id={`${id}-arrow`} viewBox="0 0 10 10" refX={9} refY={5} markerWidth={6} markerHeight={6} orient="auto-start-reverse"><path d="M0 0L10 5L0 10Z" fill="context-stroke" /></marker>
        </defs>
        <rect width="100%" height="100%" fill={`url(#${id}-dots)`} />
        <g data-testid="canvas-viewport" transform={`translate(${view.x} ${view.y}) scale(${view.zoom})`}>
          {layout.groups.map(group => <g key={group.id} data-testid={layout.mode === 'agents' ? 'canvas-lane' : 'canvas-round'} data-group-id={group.id} pointerEvents="none">
            <rect x={group.x} y={group.y} width={group.width} height={group.height} rx={16} fill="#ffffffa6" stroke="#d6deea" strokeDasharray="5 5" />
            <text x={group.x + 20} y={group.y + 26} fontSize={13} fontWeight={600} fill="#334155">{group.title}</text>
            <text x={group.x + 20} y={group.y + 46} fontSize={11} fill={group.subtitle.toLowerCase().includes('unknown') ? '#b45309' : '#64748b'}>{aggregated && layout.mode === 'agents' && group.id !== 'agent:unknown' ? 'Operation groups for this agent - repeated calls merged, not execution order' : group.subtitle}</text>
          </g>)}
          {layout.links.map(link => {
            const a = point(link.source), b = point(link.target);
            const alternate = layout.links.some(other => other.source === link.source && other.target === link.target && other.derived !== link.derived);
            const offset = alternate && link.derived ? 5 : 0;
            const from = { x: a.x + NODE_WIDTH, y: a.y + NODE_HEIGHT / 2 + offset }, to = { x: b.x, y: b.y + NODE_HEIGHT / 2 + offset };
            const bend = Math.max(32, Math.abs(to.x - from.x) / 2);
            const highlighted = selectedNode === link.source || selectedNode === link.target;
            const fromAgent = layout.owners.get(link.source), toAgent = layout.owners.get(link.target);
            const crossAgent = !!fromAgent && !!toAgent && fromAgent !== toAgent;
            const skipNodes = !crossAgent && (to.x - from.x > 220 || to.x < from.x);
            const rail = Math.min(a.y, b.y) - 12 - offset;
            const route = skipNodes
              ? ['M', from.x, from.y, 'C', from.x + 24, from.y, from.x + 24, rail, from.x + 36, rail,
                'L', to.x - 36, rail, 'C', to.x - 24, rail, to.x - 24, to.y, to.x, to.y].join(' ')
              : ['M', from.x, from.y, 'C', from.x + bend, from.y, to.x - bend, to.y, to.x, to.y].join(' ');
            const transfer = crossAgent ? `${layout.agentLabels.get(fromAgent!)} → ${layout.agentLabels.get(toAgent!)}` : '';
            return <g key={`${link.source}:${link.target}:${link.derived}`}><path data-cross-agent={crossAgent || undefined} data-source={link.source} data-target={link.target} data-evidence-count={'count' in link ? Number(link.count) : 1} data-derivation={link.derived ? 'protocol_derived' : 'recorded'}
              d={route}
              fill="none" stroke={link.derived ? '#d97706' : highlighted ? '#7c3aed' : crossAgent ? '#2563eb' : '#8293aa'} strokeWidth={highlighted ? 2.5 : 1.8}
              strokeDasharray={link.derived ? '5 5' : undefined} markerEnd={`url(#${id}-arrow)`}>
              <title>{'count' in link ? String(link.count) + ' original projected relationships. ' : ''}{transfer ? `${transfer} · ` : ''}{link.derived ? 'Includes protocol-derived evidence' : 'Recorded dependency'}{link.collapsed ? ' · payload/transport nodes collapsed' : ''}</title>
            </path></g>;
          })}
          {layout.nodes.map(node => {
            const p = point(node.id), model = node.kind === 'model_response', tool = ['tool_call', 'tool_batch'].includes(node.kind ?? '');
            const color = model ? '#7c3aed' : tool ? '#0d9488' : node.kind === 'verification' ? '#15803d' : ['message_send', 'message_receive'].includes(node.kind ?? '') ? '#2563eb' : '#475569';
            const agent = layout.owners.get(node.id);
            const agentName = agent ? layout.agentLabels.get(agent) : undefined;
            const memberIds = aggregated ? compact.members.get(node.id) ?? [node.id] : [node.id];
            const label = memberIds.length > 1 ? (model ? 'Model replies' : node.label) + ' x' + memberIds.length : layout.aggregates.has(node.id) ? 'Aggregate replies'
              : layout.mode === 'agents' && model && agentName ? 'Process: ' + agentName
              : node.kind === 'message_receive' && node.label.startsWith('Return from ') ? 'Return: ' + node.label.slice(12)
              : titles.get(node.id) ?? node.label;
            return <g key={node.id} data-node-id={node.id} data-kind={node.kind} data-testid="canvas-node" data-aggregate-count={memberIds.length} data-selected={selectedNode === node.id || undefined} data-dependency-unknown={layout.unknownInputs.has(node.id) || undefined} role="button" tabIndex={0} aria-label={label}
              transform={`translate(${p.x} ${p.y})`} style={{ cursor: 'grab', outlineOffset: 3 }}
              onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); select(node.id); } }}>
              <rect width={NODE_WIDTH} height={NODE_HEIGHT} rx={14} fill="#fff" stroke={selectedNode === node.id ? color : '#cbd5e1'} strokeWidth={selectedNode === node.id ? 3 : 1.5} />
              <rect x={12} y={13} width={30} height={30} rx={9} fill={color} />
              <text x={27} y={33} textAnchor="middle" fontSize={model ? 11 : 15} fontWeight={600} fill="#fff">{model ? 'AI' : tool ? '>_' : node.kind === 'verification' ? '✓' : '↗'}</text>
              <text x={50} y={32} fontSize={12} fontWeight={600} fill="#1e293b">{label.length > 17 ? label.slice(0, 16) + '…' : label}</text>
              <text x={12} y={63} fontSize={10} fill={layout.unknownInputs.has(node.id) || layout.ungrouped.has(node.id) ? '#b45309' : '#64748b'}>{layout.unknownInputs.has(node.id) ? 'Input dependency Unknown' : memberIds.length > 1 ? 'Choose an individual operation' : layout.aggregates.has(node.id) ? 'Receives ' + layout.aggregates.get(node.id) + ' agent returns' : layout.ungrouped.has(node.id) ? 'Reply ownership unknown' : model ? 'Text & reasoning in details' : tool ? 'Arguments & return in details' : 'Click to inspect evidence'}</text>
              <circle cx={0} cy={NODE_HEIGHT / 2} r={4} fill="#fff" stroke={color} /><circle cx={NODE_WIDTH} cy={NODE_HEIGHT / 2} r={4} fill="#fff" stroke={color} />
              <title>{label} · {node.id}</title>
            </g>;
          })}
          {!layout.nodes.length && <text x={24} y={40} fill="#64748b">No retained actions. Inspect the full evidence graph.</text>}
        </g>
      </svg>
    </div>
  </Space>;
}
