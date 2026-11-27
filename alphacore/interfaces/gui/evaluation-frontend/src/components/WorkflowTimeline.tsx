import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Card, Empty, Space, Switch, Tag, Typography } from 'antd';
import type { GraphNode, Edge } from './graphView';
import { agentOwners } from './workflowCanvas';

type Interval = { id: string; started_at: number; ended_at: number; duration_sec: number; is_context: boolean; timing_scope: string };
type Clock = { clock_domain: string; origin_sec: number; end_sec: number; rows: Interval[] };
type Segment = { started_at: number; ended_at: number; count: number; node_ids: string[] };
type ClockStats = Record<string, unknown> & { clock_domain: string; max_concurrency: number; segments?: Segment[] };
export type TimelineEvidence = Record<string, unknown> & {
  timeline?: Clock[]; intervals: ClockStats[];
  unplaced_intervals?: { id: string; reason: string; duration_sec?: number | null }[];
};
const seconds = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? `${value.toFixed(3)} s` : 'Unknown';

export default function WorkflowTimeline({ timing, nodes, edges, titles, selected, onSelect, attempt }: {
  timing?: TimelineEvidence; nodes: GraphNode[]; edges: Edge[]; titles: Map<string, string>;
  selected: string; onSelect: (id: string) => void; attempt: Record<string, unknown>;
}) {
  const host = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(1100);
  const [zoom, setZoom] = useState(1);
  const [contexts, setContexts] = useState(true);
  const [byAgent, setByAgent] = useState(false);
  const clocks = timing?.timeline ?? [];
  const owners = agentOwners(nodes, edges);
  const nodeById = new Map(nodes.map(n => [n.id, n]));
  const agentLabel = (id: string) => {
    const owner = owners.get(id);
    const node = owner ? nodes.find(n => n.agent_id === owner) : undefined;
    return owner ? String(node?.agent_label ?? node?.agent_name ?? owner) : 'Agent unknown';
  };
  const unplaced = timing?.unplaced_intervals ?? nodes.filter(n => n.type === 'behavior' && n.id !== 'workflow').map(n => ({ id: n.id, reason: 'Comparable timing unavailable', duration_sec: n.duration_sec }));
  useEffect(() => {
    const element = host.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const labelWidth = 242;
  const plotWidth = Math.max(590, width - labelWidth - 60) * zoom;
  return <Space direction="vertical" size="middle" style={{ width: '100%' }} data-testid="workflow-timeline">
    <Space wrap>
      <Tag>Workflow wall time: {seconds(attempt.duration_sec)}</Tag>
      <Tag color="blue">{clocks.reduce((n, c) => n + c.rows.length, 0)} aligned actions</Tag>
      <Tag color={unplaced.length ? 'orange' : 'green'}>{unplaced.length} actions with unknown alignment</Tag>
    </Space>
    <Alert type="info" showIcon title="Intervals show when recorded actions were active, including waiting." description="Outlined parent intervals include their nested tools or delegated agents. They are excluded from leaf overlap counts. Overlap is not proof of parallel GPU decoding; blank time is unobserved activity, not measured idle time." />
    <Space wrap>
      <Button aria-label="Timeline zoom out" onClick={() => setZoom(v => Math.max(1, v - .5))}>Time −</Button>
      <Button aria-label="Timeline zoom in" onClick={() => setZoom(v => Math.min(8, v + .5))}>Time +</Button>
      <Button onClick={() => { setZoom(1); host.current?.querySelectorAll('[data-timeline-scroll]').forEach(element => { element.scrollLeft = 0; }); }}>Fit time axis</Button>
      <Switch checked={contexts} onChange={setContexts} checkedChildren="Show parent spans" unCheckedChildren="Leaf intervals only" />
      <Switch checked={byAgent} onChange={setByAgent} disabled={!owners.size} checkedChildren="Rows by agent" unCheckedChildren="Rows by start time" />
    </Space>
    <div ref={host} style={{ width: '100%', minWidth: 0 }}>
      {!clocks.length && <Empty description="No comparable start/end timestamps were captured. Known durations remain below; no serial/parallel schedule is inferred." />}
      {clocks.map((clock, clockIndex) => {
        let rows = clock.rows.filter(row => contexts || !row.is_context);
        if (byAgent) rows = [...rows].sort((a, b) => agentLabel(a.id).localeCompare(agentLabel(b.id)) || String(owners.get(a.id) ?? '').localeCompare(String(owners.get(b.id) ?? '')) || a.started_at - b.started_at);
        const span = Math.max(.001, clock.end_sec - clock.origin_sec);
        const x = (instant: number) => labelWidth + (instant - clock.origin_sec) / span * plotWidth;
        const stats = timing?.intervals.find(item => item.clock_domain === clock.clock_domain);
        const height = Math.max(150, 64 + rows.length * 48);
        const totalWidth = labelWidth + plotWidth + 24;
        return <Card key={clock.clock_domain} size="small" style={{ marginBottom: 12 }} title={`Recorded clock ${clockIndex + 1} · ${seconds(clock.end_sec - clock.origin_sec)} observed span`}>
          <Space wrap style={{ marginBottom: 12 }}>
            <Tag color={stats && stats.max_concurrency > 1 ? 'orange' : 'green'}>{stats ? `Leaf activity overlap peak: ${stats.max_concurrency}` : 'Leaf overlap: Unknown'}</Tag>
            <Typography.Text type="secondary">{stats && stats.max_concurrency > 1 ? 'Shaded bands mark overlapping recorded leaf intervals.' : stats?.max_concurrency === 1 ? 'Recorded leaf intervals do not overlap. Missing intervals may change the complete picture.' : 'Insufficient nonzero leaf intervals to assess overlap.'}</Typography.Text>
          </Space>
          <div data-timeline-scroll style={{ width: '100%', maxHeight: 620, overflow: 'auto', border: '1px solid #e2e8f0', borderRadius: 8 }}>
            <svg data-testid="gantt-chart" aria-label={`Execution Gantt chart, clock ${clockIndex + 1}`} width={totalWidth} height={height} style={{ display: 'block', background: '#fff' }}>
              <rect x={0} y={0} width={totalWidth} height={42} fill="#f1f5f9" />
              <text x={12} y={26} fontSize={12} fontWeight={600} fill="#334155">Action / recorded scope</text>
              {Array.from({ length: 6 }, (_, i) => {
                const tick = labelWidth + i / 5 * plotWidth;
                return <g key={i}><line x1={tick} x2={tick} y1={42} y2={height} stroke="#e2e8f0" /><text x={tick} y={26} textAnchor={i === 5 ? 'end' : i === 0 ? 'start' : 'middle'} fontSize={11} fill="#475569">{(i / 5 * span).toFixed(1)} s</text></g>;
              })}
              {(stats?.segments ?? []).filter(segment => segment.count > 1).map((segment, i) => <rect key={i} data-testid="gantt-overlap" x={x(segment.started_at)} y={42} width={Math.max(0, x(segment.ended_at) - x(segment.started_at))} height={height - 42} fill="#f59e0b" opacity={.12}><title>{segment.count} recorded leaf activities overlap · {seconds(segment.ended_at - segment.started_at)}</title></rect>)}
              {rows.map((row, i) => {
                const node = nodeById.get(row.id);
                const originalLabel = titles.get(row.id) ?? node?.label ?? row.id;
                const label = row.timing_scope.includes('turn') || row.timing_scope.includes('assistant_message') ? originalLabel.replace('Model reply', 'Agent turn') : originalLabel;
                const top = 48 + i * 48;
                const left = x(row.started_at), barWidth = Math.max(0, x(row.ended_at) - left);
                const tool = node?.kind === 'tool_call' || node?.kind === 'tool_batch';
                const color = row.is_context ? '#7c3aed' : tool ? '#0d9488' : '#2563eb';
                const scope = row.is_context ? 'Parent span · includes nested work' : row.timing_scope.includes('turn') || row.timing_scope.includes('assistant_message') ? 'Native turn · not decode-only' : tool ? 'Native tool interval' : 'Recorded action interval';
                const labelBeforeBar = barWidth <= 85 && left + barWidth + 65 > totalWidth;
                const durationX = barWidth > 85 ? left + barWidth - 7 : labelBeforeBar ? left - 7 : left + barWidth + 7;
                return <g key={row.id} data-testid="gantt-row" data-node-id={row.id} data-context={row.is_context} data-selected={selected === row.id || undefined} data-start={row.started_at} data-end={row.ended_at}
                  role="button" tabIndex={0} aria-label={`${label}, ${seconds(row.duration_sec)}`} style={{ cursor: 'pointer' }} onClick={() => onSelect(row.id)}
                  onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); onSelect(row.id); } }}>
                  <rect x={0} y={top - 4} width={totalWidth} height={48} fill={selected === row.id ? '#eff6ff' : 'transparent'} />
                  <text x={12} y={top + 13} fontSize={12} fontWeight={600} fill="#1e293b">{label.length > 29 ? label.slice(0, 28) + '…' : label}</text>
                  <text x={12} y={top + 30} fontSize={9} fill="#64748b">{byAgent ? agentLabel(row.id).slice(0, 33) : scope}</text>
                  {row.duration_sec === 0 ? <circle cx={left} cy={top + 15} r={4} fill={color} /> : <rect data-testid="gantt-bar" x={left} y={top + (row.is_context ? 8 : 3)} width={Math.max(.5, barWidth)} height={row.is_context ? 14 : 24} rx={4}
                    fill={row.is_context ? '#ede9fe' : color} stroke={color} strokeWidth={selected === row.id ? 2.5 : 1} strokeDasharray={row.is_context ? '4 3' : undefined} />}
                  <text x={durationX} y={top + 19} textAnchor={barWidth > 85 || labelBeforeBar ? 'end' : 'start'} fontSize={10} fill={barWidth > 85 && !row.is_context ? '#fff' : '#334155'}>{seconds(row.duration_sec)}</text>
                  <title>{label} · start +{seconds(row.started_at - clock.origin_sec)} · duration {seconds(row.duration_sec)} · {scope} · {agentLabel(row.id)}</title>
                </g>;
              })}
            </svg>
          </div>
          <Typography.Paragraph type="secondary" style={{ margin: '10px 0 0' }}>t=0 is the first recorded interval in this clock. Separate clocks are not synchronized. Click a bar for details.</Typography.Paragraph>
          <details><summary style={{ cursor: 'pointer', color: '#64748b' }}>Clock provenance</summary><code style={{ overflowWrap: 'anywhere' }}>{clock.clock_domain}</code></details>
        </Card>;
      })}
    </div>
    {!!unplaced.length && <details data-testid="gantt-unplaced"><summary style={{ cursor: 'pointer' }}>{unplaced.length} actions cannot be placed on the time axis</summary><Space direction="vertical" style={{ width: '100%', marginTop: 10 }}>{unplaced.map(row => <div key={row.id}><Button type="link" style={{ whiteSpace: 'normal', height: 'auto' }} onClick={() => onSelect(row.id)}>{titles.get(row.id) ?? row.id}</Button><Typography.Text type="secondary">{row.reason} · duration {seconds(row.duration_sec)}</Typography.Text></div>)}</Space></details>}
  </Space>;
}
