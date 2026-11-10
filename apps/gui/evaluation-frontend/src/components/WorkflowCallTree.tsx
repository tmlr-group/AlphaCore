import { useState } from 'react';
import { Alert, Button, Space, Tag, Tree, Typography } from 'antd';
import type { DataNode } from 'antd/es/tree';
import type { GraphNode, Edge } from './graphView';
import { callTree } from './callTree';

export default function WorkflowCallTree({ nodes, edges, titles, selected, onSelect }: {
  nodes: GraphNode[]; edges: Edge[]; titles: Map<string, string>;
  selected: string; onSelect: (id: string) => void;
}) {
  const view = callTree(nodes, edges);
  const [expanded, setExpanded] = useState<string[] | null>(null);
  const ancestors: string[] = [];
  let parent = view.parents.get(selected);
  while (parent && !ancestors.includes(parent)) { ancestors.push(parent); parent = view.parents.get(parent); }
  const root = ancestors.at(-1) ?? selected;
  if (view.unknown.has(root)) ancestors.push('unknown-ownership-group');
  const item = (node: GraphNode): DataNode => ({
    key: node.id,
    title: <span data-testid="call-tree-node" data-node-id={node.id} style={{ whiteSpace: 'normal', overflowWrap: 'anywhere' }}>
      {titles.get(node.id) ?? node.label}
      {node.agent_label != null && <Tag style={{ marginLeft: 8 }}>{String(node.agent_label)}</Tag>}
      {view.unknown.has(node.id) && <Tag color="orange">{view.unknown.get(node.id)}</Tag>}
    </span>,
    children: view.nodes.filter(n => view.parents.get(n.id) === node.id).map(item),
  });
  const roots = view.nodes.filter(n => !view.parents.has(n.id));
  const treeData = roots.filter(n => !view.unknown.has(n.id)).map(item);
  const unknownRoots = roots.filter(n => view.unknown.has(n.id));
  if (unknownRoots.length) treeData.push({ key: 'unknown-ownership-group', selectable: false,
    title: 'Ownership Unknown', children: unknownRoots.map(item) });
  const keys = expanded ?? [...view.nodes.map(n => n.id), 'unknown-ownership-group'];
  return <Space direction="vertical" style={{ width: '100%' }} data-testid="workflow-call-tree">
    <Alert type="info" showIcon title="Call tree shows recorded ownership, not message flow or serial execution."
      description="Only unambiguous recorded contains relationships create nesting. Text, reasoning and arguments stay in event details." />
    {selected && !view.nodes.some(n => n.id === selected) && <Typography.Text type="secondary" data-testid="tree-selection-outside">
      Selected event is outside the action tree. Open Full evidence graph for its original record; no equivalent action is guessed.
    </Typography.Text>}
    <Space wrap>
      <Button onClick={() => setExpanded(null)}>Expand call tree</Button>
      <Button onClick={() => setExpanded([])}>Collapse call tree</Button>
      <Typography.Text type="secondary">{view.nodes.length} retained operations including workflow and outcome</Typography.Text>
    </Space>
    <div style={{ maxHeight: 620, overflow: 'auto', border: '1px solid #e2e8f0', borderRadius: 8, padding: 12 }}>
      <Tree blockNode showLine treeData={treeData} selectedKeys={selected ? [selected] : []}
        expandedKeys={[...new Set([...keys, ...ancestors])]}
        onExpand={value => setExpanded(value.map(String))}
        onSelect={value => { if (value.length) onSelect(String(value[0])); }} />
    </div>
  </Space>;
}
