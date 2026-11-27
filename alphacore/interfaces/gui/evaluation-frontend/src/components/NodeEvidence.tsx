import { Card, Descriptions, Typography } from 'antd';
import type { GraphNode, Edge } from './graphView';
import { toolEvidence } from './graphPresentation';

const textStyle = { whiteSpace: 'pre-wrap' as const, overflowWrap: 'anywhere' as const, maxHeight: 260, overflow: 'auto', margin: 0, padding: 12, background: '#f8fafc', borderRadius: 6 };

function Content({ value, depth = 0 }: { value: unknown; depth?: number }) {
  if (value == null) return <Typography.Text type="secondary">Unknown</Typography.Text>;
  if (typeof value === 'string') {
    if (depth < 4 && (value.trim().startsWith('{') || value.trim().startsWith('['))) {
      let parsed: unknown;
      try { parsed = JSON.parse(value); } catch { /* Keep non-JSON text verbatim. */ }
      if (parsed !== undefined) return <Content value={parsed} depth={depth + 1} />;
    }
    return <pre style={textStyle}>{value === '' ? '(empty text)' : value}</pre>;
  }
  if (depth >= 4) return <pre style={textStyle}>{JSON.stringify(value, null, 2)}</pre>;
  if (Array.isArray(value)) return value.length ? <div style={{ display: 'grid', gap: 8 }}>{value.map((item, i) => <Content key={i} value={item} depth={depth + 1} />)}</div> : <Typography.Text>(empty list)</Typography.Text>;
  if (typeof value === 'object') {
    const object = value as Record<string, unknown>;
    if (object.type === 'text' && typeof object.text === 'string' && Object.keys(object).every(k => k === 'type' || k === 'text')) return <Content value={object.text} depth={depth + 1} />;
    return Object.keys(object).length ? <Descriptions size="small" column={1} bordered items={Object.entries(object).map(([key, item]) => ({ key, label: key, children: <Content value={item} depth={depth + 1} /> }))} /> : <Typography.Text>(empty object)</Typography.Text>;
  }
  return <Typography.Text>{String(value)}</Typography.Text>;
}

export default function NodeEvidence({ node, title, nodes, edges, attempt }: { node?: GraphNode; title: string; nodes: GraphNode[]; edges: Edge[]; attempt: Record<string, unknown> }) {
  if (!node) return <Card size="small" title="Select a node" />;
  const tool = node.kind === 'tool_call' || node.kind === 'tool_batch';
  const evidence = toolEvidence(node, nodes, edges);
  const resource = node.usage ?? node.token_usage;
  const usage = resource && typeof resource === 'object' ? resource as Record<string, unknown> : {};
  const count = (value: unknown) => typeof value === 'number' && Number.isFinite(value) && value >= 0 ? String(value) : 'Unknown';
  return <Card size="small" title={title} data-testid="node-evidence">
    <Descriptions size="small" column={{ xs: 1, sm: 3 }} items={[
      { key: 'id', label: 'Event', children: node.id },
      ...(node.agent_id ? [{ key: 'agent', label: 'Agent', children: String(node.agent_label ?? node.agent_id) }] : []),
      ...(node.sender ? [{ key: 'sender', label: 'From', children: String(node.sender_label ?? node.sender) }] : []),
      ...(node.recipient ? [{ key: 'recipient', label: 'To', children: String(node.recipient_label ?? node.recipient) }] : []),
      { key: 'status', label: 'Status', children: String(node.status ?? 'Unknown') },
      { key: 'duration', label: 'Duration', children: node.duration_sec == null ? 'Unknown' : `${node.duration_sec} s` },
      ...(node.timing_scope ? [{ key: 'timing_scope', label: 'Timing scope', children: String(node.timing_scope).includes('including_tools') ? 'Native agent turn, including tools and waiting; not pure model decoding' : String(node.timing_scope).replaceAll('_', ' ') }] : []),
    ]} />
    {node.type === 'behavior' && node.id !== 'workflow' && <div data-testid="node-resources">
      <Descriptions size="small" column={{ xs: 1, sm: 3 }} items={[
        { key: 'input', label: 'Input tokens', children: count(usage.prompt_tokens ?? usage.input_tokens) },
        { key: 'output', label: 'Output tokens', children: count(usage.completion_tokens ?? usage.output_tokens) },
        { key: 'cost', label: 'Cost (USD)', children: count(node.cost_usd) },
      ]} />
      {typeof node.usage_scope === 'string' && <Typography.Paragraph type="secondary">{node.usage_scope}</Typography.Paragraph>}
    </div>}
    {node.kind === 'observation_projection' && <>
      <Typography.Title level={5}>Produced tool return</Typography.Title>
      {evidence.inputs.map(n => <Content key={n.id} value={n.content} />)}
      <Typography.Title level={5}>Actually supplied observation</Typography.Title>
      {evidence.outputs.map(n => <Content key={n.id} value={n.content} />)}
      <Typography.Paragraph type="secondary">Association follows the explicit tool call ID in the saved request. A changed page is not the full native return; its transformation rule and model-internal use remain Unknown.</Typography.Paragraph>
    </>}
    {tool ? <>
      {evidence.derived && <Typography.Paragraph type="secondary">Input relationships are protocol-derived; inspect provenance for their basis.</Typography.Paragraph>}
      <Typography.Title level={5}>Arguments</Typography.Title>
      <div data-testid="tool-arguments">{evidence.inputs.length ? evidence.inputs.map(n => <Content key={n.id} value={n.content} />) : <Typography.Text type="secondary">No arguments captured.</Typography.Text>}</div>
      <Typography.Title level={5}>Return content</Typography.Title>
      <div data-testid="tool-returns">{evidence.outputs.length ? evidence.outputs.map(n => <Content key={n.id} value={n.content} />) : <Typography.Text type="secondary">No return content captured.</Typography.Text>}</div>
    </> : node.id === 'workflow' ? <>
      <Typography.Paragraph type="secondary">Verified totals across this attempt; child usage must not be added again.</Typography.Paragraph>
      <Descriptions size="small" column={{ xs: 1, sm: 2 }} items={['input_tokens', 'output_tokens', 'duration_sec', 'cost_usd'].map(key => ({ key, label: key.replaceAll('_', ' '), children: String(attempt[key] ?? 'Unknown') }))} />
    </> : node.kind === 'observation_projection' ? null : node.type === 'data' ? <Content value={node.content} /> : evidence.outputs.map(n => <div key={n.id} style={{ marginBottom: 12 }}><Typography.Text strong>{n.kind === 'reasoning' ? 'Recorded reasoning' : ['message_send', 'message_receive'].includes(node.kind ?? '') ? 'Message content' : 'Produced content'}</Typography.Text><Content value={n.content} /></div>)}
    <details style={{ marginTop: 16 }}><summary style={{ cursor: 'pointer' }}>Raw evidence and provenance</summary><pre style={textStyle}>{JSON.stringify(node.id === 'workflow' ? { recorded_node: node, measured_attempt: attempt } : { node, input_data: evidence.inputs, output_data: evidence.outputs }, null, 2)}</pre></details>
  </Card>;
}
