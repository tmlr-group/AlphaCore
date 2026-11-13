import { Button, Space, Typography } from 'antd';
import { measureNode, truncateLabel } from './measureNode';
import { sequenceGraph } from './model';

export default function SequenceGraph({ steps, selected, onSelect }: { steps: Record<string, unknown>[]; selected: number; onSelect: (step: number) => void }) {
  const graph = sequenceGraph(steps);
  return <div>
    <Typography.Paragraph type="secondary">Recorded order · dashed links show sequence; solid labels identify exact call/return pairs. Call timing: unknown.</Typography.Paragraph>
    <Space wrap style={{ marginBottom: 12 }}>
      {graph.nodes.map((node, index) => <span key={node.id}>
        <Button title={node.label} type={selected === index ? 'primary' : 'default'} onClick={() => onSelect(index)} style={{ width: measureNode(node).width, height: measureNode(node).height }}>{truncateLabel(node.label)}</Button>
        {index < graph.nodes.length - 1 && <span aria-label="recorded sequence" style={{ padding: '0 6px', color: '#64748b' }}>┄→</span>}
      </span>)}
    </Space>
    {graph.edges.filter(edge => edge.kind === 'call_return').map((edge, i) => <Typography.Paragraph key={i}>Call/return: step {Number(edge.source) + 1} → step {Number(edge.target) + 1}</Typography.Paragraph>)}
  </div>;
}
