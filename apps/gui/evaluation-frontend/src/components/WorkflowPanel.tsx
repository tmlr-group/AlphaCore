import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { attemptParams, locateAttempt, inspectorViews, searchNodes } from './inspectorLocation';
import { foldGraph } from './graphView';
import { evidenceGaps, nodeTitles } from './graphPresentation';
import NodeEvidence from './NodeEvidence';
import InteractionRounds from './InteractionRounds';
import WorkflowTimeline from './WorkflowTimeline';
import WorkflowCallTree from './WorkflowCallTree';
import type { TimelineEvidence } from './WorkflowTimeline';
import type { GraphNode, Edge } from './graphView';
import { Alert, Button, Card, Drawer, Segmented, Descriptions, Empty, Input, Select, Space, Spin, Switch, Table, Tabs, Tag, Typography } from 'antd';

type Row = Record<string, unknown>;
export type Graph = { inspection?: Row; identity: Row; nodes: GraphNode[]; edges: Edge[]; coverage: Row & { diagnostics: string[] }; timing?: TimelineEvidence & { stages: Row[]; longest_observed_nodes: Row[]; diagnostics: string[] } };
export type WorkflowReport = { tables: { summary: Row[]; attempts: Row[]; windows: Row[]; outcomes?: Row[]; requests?: Row[] }; coverage: Row };

async function read<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal });
  if (!response.ok) throw new Error(`Workflow evidence request failed (${response.status})`);
  return response.json();
}

function display(value: unknown): string {
  if (value == null) return 'Unknown';
  if (typeof value === 'number') return Number.isInteger(value) ? String(value) : value.toFixed(3);
  return typeof value === 'string' ? value : JSON.stringify(value);
}

export function InformationFlow({ graph, attempt }: { graph: Graph; attempt: Row }) {
  const [params, setParams] = useSearchParams();
  const graphDigest = [graph.identity.result_sha256, graph.identity.source_sha256].filter(Boolean).join(':');
  const selected = params.get('wf_node') ?? '';
  const setSelected = (id: string) => {
    setParams(previous => {
      const next = new URLSearchParams(previous);
      next.set('tab', 'workflow'); next.delete('wf_details');
      for (const [key, value] of attemptParams(attempt)) next.set(key, value);
      if (id) { next.set('wf_node', id); next.set('wf_digest', graphDigest); }
      else { next.delete('wf_node'); next.delete('wf_digest'); }
      return next;
    });
  };
  const detailsOpen = !!selected && params.get('wf_details') !== 'closed';
  const setDetailsOpen = (open: boolean) => setParams(previous => {
    const next = new URLSearchParams(previous);
    if (open) next.delete('wf_details'); else next.set('wf_details', 'closed');
    return next;
  }, { replace: true });
  const [selectionMembers, setSelectionMembers] = useState<string[]>([]);
  const selectNode = (id: string) => { setSelected(id); setSelectionMembers([]); };
  const selectGroup = (ids: string[]) => { setSelected(ids[0]); setSelectionMembers(ids); };
  const requestedMode = params.get('wf_view') ?? 'timeline';
  const mode = inspectorViews.includes(requestedMode) ? requestedMode : 'timeline';
  const setMode = (value: string) => setParams(previous => {
    const next = new URLSearchParams(previous); next.set('wf_view', value);
    next.set('tab', 'workflow');
    for (const [key, field] of attemptParams(attempt)) next.set(key, field);
    return next;
  });
  const query = params.get('wf_q') ?? '';
  const kind = params.get('wf_kind') ?? '';
  const updateFilter = (key: string, value: string) => setParams(previous => {
    const next = new URLSearchParams(previous);
    if (value) next.set(key, value); else next.delete(key);
    return next;
  }, { replace: true });
  const matches = searchNodes(graph.nodes, query, kind, graph.edges);
  const [direction, setDirection] = useState<'upstream' | 'downstream'>('upstream');
  const [expanded, setExpanded] = useState(true);
  const [ownership, setOwnership] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [folded, setFolded] = useState<string[]>([]);
  const titles = nodeTitles(graph.nodes, graph.edges);
  const gaps = evidenceGaps(graph.coverage.diagnostics);
  const groups = graph.nodes.filter(n => n.id !== 'workflow' && n.type === 'behavior' && graph.edges.some(e => e.kind === 'contains' && e.source === n.id));
  const view = foldGraph(graph.nodes, graph.edges, folded);
  const visible = view.nodes.filter(n => expanded || ['input', 'workflow', 'output'].includes(n.id));
  const edges = view.edges.filter(e => e.kind !== 'contains');
  const members = graph.nodes.filter(n => view.anchor(n.id) === selected).map(n => n.id);
  const related = new Set([selected, ...members]);
  const pending = [selected, ...members];
  while (pending.length) {
    const current = pending.pop();
    for (const edge of graph.edges.filter(e => e.kind !== 'contains')) {
      const [a, b] = direction === 'upstream' ? [edge.target, edge.source] : [edge.source, edge.target];
      if (a === current && !related.has(b)) { related.add(b); pending.push(b); }
    }
  }
  const visibleRelated = new Set([...related].map(view.anchor));
  // Bounded relaxation also handles adapter graphs containing feedback cycles.
  const depth = new Map(visible.map(n => [n.id, 0]));
  for (let pass = 0; pass < Math.min(visible.length, 12); pass++) {
    let changed = false;
    for (const edge of edges) {
      if (!depth.has(edge.source) || !depth.has(edge.target)) continue;
      const next = Math.min((depth.get(edge.source) ?? 0) + 1, 12);
      if (next > (depth.get(edge.target) ?? 0)) { depth.set(edge.target, next); changed = true; }
    }
    if (!changed) break;
  }
  const rows = new Map<number, number>();
  const positions = new Map(visible.map(n => {
    const column = depth.get(n.id) ?? 0;
    const row = rows.get(column) ?? 0;
    rows.set(column, row + 1);
    return [n.id, { x: 24 + column * 260, y: 24 + row * 92 }];
  }));
  const width = Math.max(800, ...[...positions.values()].map(p => p.x + 240));
  const height = Math.max(240, ...[...positions.values()].map(p => p.y + 90));
  const sourceChanged = !!params.get('wf_digest') && params.get('wf_digest') !== graphDigest;
  const node = sourceChanged ? undefined : graph.nodes.find(n => n.id === selected);
  return <Space direction="vertical" style={{ width: '100%' }} size="middle">
    <Alert type="info" showIcon title="Recorded and explicitly labeled protocol-derived relationships are shown. Message order alone does not establish information flow." description={`Evidence: ${display(graph.coverage.source)} · Internal completeness: ${display(graph.coverage.internal_completeness)}`} />
    {graph.coverage.diagnostics.length > 0 && <Alert type="warning" title="Evidence gaps" description={<ul data-testid="evidence-gaps" style={{ margin: 0, paddingLeft: 20 }}>{gaps.map(gap => <li key={gap.code} title={gap.code}>{gap.label}{gap.count > 1 && <Tag style={{ marginLeft: 8 }}>×{gap.count} occurrences</Tag>}</li>)}</ul>} />}
    <div style={{ width: '100%', minWidth: 0, overflowX: 'auto' }}><Segmented aria-label="Information flow view" value={mode} onChange={value => { setMode(value); }} options={[{ value: 'tree', label: 'Call tree' }, { value: 'timeline', label: 'Timeline / Gantt' }, { value: 'rounds', label: 'Workflow canvas' }, { value: 'evidence', label: 'Full evidence graph' }]} /></div>
    {node && <Space wrap data-testid="workflow-selection">
      <Tag color="purple">Selected: {titles.get(node.id) ?? node.label}</Tag>
      <Typography.Text type="secondary" style={{ overflowWrap: 'anywhere' }}>{node.id}</Typography.Text>
      <Button onClick={() => setDetailsOpen(true)}>Show event details</Button>
      <Button onClick={() => { setSelected(''); setSelectionMembers([]); }}>Clear selection</Button>
      {mode === 'timeline' && !graph.timing?.timeline?.some(clock => clock.rows.some(row => row.id === selected))
        && <Tag color="orange">Selected event time alignment Unknown</Tag>}
    </Space>}
    {mode === 'tree' ? <WorkflowCallTree nodes={graph.nodes} edges={graph.edges} titles={titles}
      selected={selected} onSelect={selectNode} /> : mode === 'timeline' ? <WorkflowTimeline timing={graph.timing} nodes={graph.nodes} edges={graph.edges} titles={titles} selected={selected} onSelect={selectNode} attempt={attempt} /> : mode === 'rounds' ? <InteractionRounds onSelectGroup={selectGroup} nodes={graph.nodes} edges={graph.edges} titles={titles} selected={selected} onSelect={selectNode} /> : <>
    <Space wrap>
      <Switch checked={expanded} onChange={setExpanded} checkedChildren="Expanded" unCheckedChildren="Workflow only" />
      <Switch checked={ownership} onChange={setOwnership} checkedChildren="Ownership edges" unCheckedChildren="Data / control edges" />
      <Select mode="multiple" style={{ minWidth: 240 }} placeholder="Collapse recorded agent/stage groups" value={folded} disabled={!groups.length} onChange={value => { setFolded(value); setSelected('workflow'); }} options={groups.map(n => ({ value: n.id, label: titles.get(n.id) ?? n.label }))} />
      <Select value={direction} onChange={setDirection} options={[{ value: 'upstream', label: 'Trace inputs' }, { value: 'downstream', label: 'Trace consumers' }]} />
      <Button onClick={() => setZoom(Math.max(.3, zoom - .2))}>Zoom −</Button>
      <Button onClick={() => setZoom(Math.min(2, zoom + .2))}>Zoom +</Button>
      <Typography.Text type="secondary">Scroll to pan · select a node for evidence</Typography.Text>
    </Space>
    {graph.edges.some(e => e.derivation === "protocol_derived") && <Tag color="orange">Dotted links: protocol-derived relationships</Tag>}
    <div style={{ maxHeight: 560, overflow: 'auto', border: '1px solid #d9d9d9', borderRadius: 8, background: '#f8fafc' }}>
      <svg aria-label="Agent information-flow graph" width={width * zoom} height={height * zoom} viewBox={`0 0 ${width} ${height}`}>
        <defs><marker id="flow-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M 0 0 L 10 5 L 0 10 z" fill="#64748b" /></marker></defs>
        {view.edges.filter(e => ownership || e.kind !== 'contains').map((e, i) => {
          const from = positions.get(e.source), to = positions.get(e.target);
          if (!from || !to) return null;
          const highlighted = visibleRelated.has(e.source) && visibleRelated.has(e.target) && e.kind !== 'contains';
          return <path key={i} data-source={e.source} data-target={e.target} data-derivation={e.derivation ?? "recorded"} d={`M${from.x + 210},${from.y + 30} C${from.x + 240},${from.y + 30} ${to.x - 30},${to.y + 30} ${to.x},${to.y + 30}`} fill="none" stroke={highlighted ? '#1677ff' : '#94a3b8'} strokeWidth={highlighted ? 2.5 : 1} strokeDasharray={e.derivation === 'protocol_derived' ? '2 3' : e.kind === 'contains' ? '4 5' : e.kind === 'control' ? '8 4' : undefined} markerEnd="url(#flow-arrow)"><title>{e.collapsed ? `Collapsed boundary: ${e.kind} (${e.count} recorded edges)` : e.kind}{e.derivation === 'protocol_derived' ? ' · Protocol-derived relationship; not a recorded dependency ID' : ''}</title></path>;
        })}
        {visible.map(n => {
          const p = positions.get(n.id)!;
          return <g key={n.id} role="button" tabIndex={0} aria-label={titles.get(n.id) ?? n.label} data-node-id={n.id} onClick={() => selectNode(n.id)} onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') selectNode(n.id); }} style={{ cursor: 'pointer' }}>
            <rect x={p.x} y={p.y} width={210} height={64} rx={n.type === 'data' ? 4 : 12} fill={n.type === 'data' ? '#eff6ff' : '#fff'} stroke={visibleRelated.has(n.id) ? '#1677ff' : '#94a3b8'} strokeWidth={selected === n.id ? 3 : 1} />
            <text x={p.x + 12} y={p.y + 24} fontSize={12} fill="#0f172a">{(titles.get(n.id) ?? n.label).slice(0, 29)}</text>
            <text x={p.x + 12} y={p.y + 46} fontSize={10} fill="#475569">{n.type === 'data' ? 'Data' : 'Action'}{n.duration_sec != null ? ` · ${display(n.duration_sec)} s` : ''}</text>
            <title>{titles.get(n.id) ?? n.label} ({n.id})</title>
          </g>;
        })}
      </svg>
    </div>
    </>}
    {selected && !node && <Alert type="warning" title={sourceChanged
      ? 'Saved link source changed. Selection is not rebound to another call.'
      : 'Linked event is unavailable in this saved execution.'} />}
    <Card size="small" title="Search this saved execution">
      <Space wrap>
        <Input.Search aria-label="Search saved evidence" value={query}
          placeholder="Call ID, tool, candidate, text or evidence"
          onChange={e => updateFilter('wf_q', e.target.value)} allowClear style={{ width: 'min(360px, 80vw)' }} />
        <Select aria-label="Filter event kind" value={kind} style={{ minWidth: 180 }}
          onChange={value => updateFilter('wf_kind', value)} options={[{ value: '', label: 'All event kinds' },
            ...[...new Set(graph.nodes.map(n => n.kind ?? 'unknown'))].sort().map(value => ({ value, label: value }))]} />
      </Space>
      <Typography.Paragraph type="secondary">Search covers the loaded saved execution only, including exact retained payloads. It does not query other runs or unretained context.</Typography.Paragraph>
      {(query || kind) && <Table size="small" rowKey="id" dataSource={matches}
        pagination={{ pageSize: 10, showSizeChanger: false }} scroll={{ x: true }}
        columns={[{ title: 'Event', dataIndex: 'id', render: (id: string) =>
          <Button type="link" onClick={() => selectNode(id)}>{titles.get(id) ?? id}</Button> },
          { title: 'Kind', dataIndex: 'kind' }, { title: 'Identity', dataIndex: 'id' }]} />}
      <Typography.Text>{query || kind ? matches.length : graph.nodes.length} matching events</Typography.Text>
      <Typography.Paragraph copyable={{ text: window.location.href }}>Copy current view link</Typography.Paragraph>
    </Card>
    {graph.inspection && <Card size="small" title="Bio retained evidence" data-testid="bio-evidence-summary">
      <Descriptions size="small" column={{ xs: 1, sm: 2 }} items={['model_calls', 'tool_calls',
        'tool_status', 'published_effects', 'negative_effects', 'zero_effects']
        .map(key => ({ key, label: key.replaceAll('_', ' '), children: display(graph.inspection?.[key]) }))} />
      {graph.inspection.state_summary != null && <Descriptions size="small" column={{ xs: 1, sm: 2 }}
        items={Object.entries(graph.inspection.state_summary as Row)
          .filter(([, value]) => typeof value === 'number')
          .map(([key, value]) => ({ key, label: key.replaceAll('_', ' '), children: display(value) }))} />}
      <Typography.Paragraph>Controller materialization lineage: {display((graph.inspection.materialization as Row | undefined)?.lineage)}.</Typography.Paragraph>
      <Typography.Paragraph type="secondary">Produced returns and supplied observations are separate nodes. Numeric agreement is not controller lineage; unverified dependencies remain Unknown.</Typography.Paragraph>
    </Card>}
    <Drawer title="Event details" open={detailsOpen && !!node} mask={false} onClose={() => setDetailsOpen(false)}
      width="min(640px, 100vw)" destroyOnHidden>
      {selectionMembers.length > 1 && <Card size="small" title={String(selectionMembers.length) + ' individual operations'} style={{ marginBottom: 16 }}>
        <Typography.Paragraph type="secondary">This group summarizes repeated operations, not a single call. Select an operation to inspect its original evidence and usage.</Typography.Paragraph>
        <Space wrap data-testid="aggregate-members">{selectionMembers.map(id => <Button key={id} type={id === selected ? 'primary' : 'default'}
          onClick={() => setSelected(id)}>{titles.get(id) ?? id}</Button>)}</Space>
      </Card>}
      <NodeEvidence node={node} title={node ? titles.get(node.id) ?? node.label : 'Select a node'}
        nodes={graph.nodes} edges={graph.edges} attempt={attempt} />
    </Drawer>
    {graph.timing && <Card size="small" title="Observed timing and dependencies">
      <Typography.Paragraph type="secondary">{display(graph.timing.scope)}</Typography.Paragraph>
      <Descriptions size="small" items={['leaf_nodes', 'timed_nodes', 'interval_nodes', 'observed_dependency_path_sec', 'path_duration_coverage_complete'].map(key => ({ key, label: key.replaceAll('_', ' '), children: display(graph.timing?.[key]) }))} />
      <Table<Row> size="small" pagination={false} scroll={{ x: true }} rowKey={r => String(r.kind)} dataSource={graph.timing.stages} columns={['kind', 'nodes', 'timed_nodes', 'observed_work_sec', 'total_work_sec'].map(key => ({ title: key.replaceAll('_', ' '), dataIndex: key, render: display }))} />
      <Table<Row> size="small" pagination={false} scroll={{ x: true }} rowKey={r => String(r.clock_domain)} dataSource={graph.timing.intervals} columns={['clock_domain', 'nodes', 'active_sec', 'gap_sec', 'average_parallelism', 'max_concurrency'].map(key => ({ title: key.replaceAll('_', ' '), dataIndex: key, render: display }))} />
      {graph.timing.diagnostics.length > 0 && <Alert type="warning" title={graph.timing.diagnostics.join('; ')} />}
      <Typography.Text type="secondary">Gaps and parallelism cover recorded intervals only. Collapse controls require explicit ownership groups; expand groups to trace individual events.</Typography.Text>
    </Card>}

  </Space>;
}

function AttemptGraph({ runId, attempt }: { runId: string; attempt: Row }) {
  const [graph, setGraph] = useState<Graph | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const abort = new AbortController();
    const query = new URLSearchParams({ task_id: String(attempt.task_id), sample_index: String(attempt.sample_index ?? 0) });
    if (attempt.attempt_id) query.set('attempt_id', String(attempt.attempt_id));
    if (attempt.execution_index != null) query.set('execution_index', String(attempt.execution_index));
    read<Graph>(`/api/runs/${encodeURIComponent(runId)}/workflow/graph?${query}`, abort.signal)
      .then(setGraph).catch(e => { if (!abort.signal.aborted) setError(String(e)); });
    return () => abort.abort();
  }, [runId, attempt]);
  if (error) return <Alert type="error" title={error} />;
  return graph ? <InformationFlow graph={graph} attempt={attempt} /> : <Spin />;
}

export default function WorkflowPanel({ runId, report, error }: { runId: string; report: WorkflowReport | null; error: string }) {
  const [params, setParams] = useSearchParams();
  const selected = locateAttempt(report?.tables.attempts ?? [], params);
  const setSelected = (index: number) => {
    const attempt = report?.tables.attempts[index];
    if (!attempt) return;
    setParams(previous => {
      const next = new URLSearchParams(previous);
      for (const [key, value] of attemptParams(attempt)) next.set(key, value);
      next.set('tab', 'workflow'); next.delete('wf_node'); next.delete('wf_digest');
      return next;
    });
  };
  if (error) return <Alert type="error" title={error} />;
  if (!report) return <Spin />;
  const summary = report.tables.summary[0] ?? {};
  const attempts = report.tables.attempts;
  const fields = ['score_kind', 'correct', 'observed', 'attempts', 'retries', 'sample_latency_p50_sec', 'sample_latency_p95_sec', 'correct_per_sec', 'total_input_tokens', 'total_output_tokens', 'output_tokens_per_correct', 'total_cost_usd'];
  const attempt = attempts[selected];
  return <Space direction="vertical" style={{ width: '100%' }} size="middle">
    <Descriptions bordered size="small" column={{ xs: 1, sm: 2, lg: 3 }} items={fields.map(key => ({ key, label: key.replaceAll('_', ' '), children: display(summary[key]) }))} />
    <Typography.Text type="secondary">Resource totals include failed attempts and retries. Unknown values indicate missing evidence. Throughput uses complete dispatch windows.</Typography.Text>
    <Tabs items={[
      { key: 'graph', label: 'Information flow', children: <Space direction="vertical" style={{ width: '100%' }}>
        <Select style={{ minWidth: 320, maxWidth: '100%' }} value={attempt ? selected : undefined} onChange={setSelected} placeholder="Select an execution attempt" options={attempts.map((a, i) => ({ value: i, label: `${a.task_id} / sample ${a.sample_index} / attempt ${i + 1} — ${a.score_status}` }))} />
        {attempt && <AttemptGraph key={`${runId}:${selected}`} runId={runId} attempt={attempt} />}
        {!attempt && <Empty description={attempts.length
          ? "Linked execution is missing or ambiguous. Select an execution explicitly."
          : "No saved executions"} />}
      </Space> },
      { key: 'requests', label: 'Model requests', children: <Space direction="vertical" style={{ width: '100%' }}>
        <Typography.Text type="secondary">Task-bound provider summaries retain request usage, including responses absent from native history. They do not establish links to history messages or tool events by order.</Typography.Text>
        <Table<Row> size="small" scroll={{ x: true }} rowKey={r => `${r.execution_id}:${r.call_id}`} dataSource={report.tables.requests ?? []} columns={['task_id', 'agent_label', 'call_index', 'call_id', 'status_code', 'input_tokens', 'output_tokens', 'duration_sec', 'native_history_join', 'message_count', 'follows_tool_result', 'reported_tool_call_counts', 'finish_reasons', 'usage_status'].map(key => ({ title: key.replaceAll('_', ' '), dataIndex: key, render: display }))} />
      </Space> },
      { key: 'costs', label: 'Costs by outcome', children: <Space direction="vertical" style={{ width: '100%' }}>
        <Typography.Text type="secondary">Includes every saved execution in this run's verified history. Unscored attempts remain separate from wrong answers. Duration sums are work totals, not elapsed workflow time. Separate runs are not silently treated as retries.</Typography.Text>
        <Table<Row> size="small" pagination={false} scroll={{ x: true }} rowKey={r => String(r.outcome)} dataSource={report.tables.outcomes ?? []} columns={['outcome', 'attempts', 'observed_input_tokens', 'total_input_tokens', 'observed_output_tokens', 'total_output_tokens', 'total_duration_sec', 'total_cost_usd', 'missing_input_tokens', 'missing_output_tokens'].map(key => ({ title: key.replaceAll('_', ' '), dataIndex: key, render: display }))} />
      </Space> },
      { key: 'windows', label: 'Throughput windows', children: <Table<Row> size="small" rowKey={r => String(r.window_id)} dataSource={report.tables.windows} scroll={{ x: true }} columns={['window_id', 'duration_sec', 'observed_samples', 'correct', 'correct_per_sec', 'coverage_complete', 'boundary'].map(key => ({ title: key.replaceAll('_', ' '), dataIndex: key, render: display }))} /> },
      { key: 'coverage', label: <span>Coverage <Tag>Evidence</Tag></span>, children: <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{JSON.stringify(report.coverage, null, 2)}</pre> },
    ]} />
  </Space>;
}
