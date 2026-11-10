import { useEffect, useState } from 'react';
import { Alert, Card, Spin, Table, Typography } from 'antd';

type Summary = Record<string, unknown> & { run: string };

export default function WorkflowComparison({ runs }: { runs: string }) {
  const [rows, setRows] = useState<Summary[] | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const abort = new AbortController();
    Promise.all(runs.split(',').filter(Boolean).map(async run => {
      const response = await fetch(`/api/runs/${encodeURIComponent(run)}/workflow`, { signal: abort.signal });
      if (!response.ok) throw new Error(`Cannot read workflow measurements for ${run}`);
      const report = await response.json();
      return report.tables.summary[0] as Summary;
    })).then(setRows).catch(e => { if (!abort.signal.aborted) setError(String(e)); });
    return () => abort.abort();
  }, [runs]);
  const fields = ['run', 'accuracy', 'attempts', 'retries', 'sample_latency_p50_sec', 'sample_latency_p95_sec', 'correct_per_sec', 'total_input_tokens', 'total_output_tokens', 'output_tokens_per_correct', 'total_cost_usd'];
  return <Card title="Workflow efficiency comparison" size="small" style={{ marginBottom: 24 }}>
    <Typography.Paragraph type="secondary">Compare matched tasks, scorers, budgets and resource settings. Totals include failed attempts. Unknown values indicate insufficient evidence; each run's Workflow tab provides coverage and observation windows.</Typography.Paragraph>
    {error ? <Alert type="error" title={error} /> : rows ? <Table<Summary> size="small" rowKey="run" pagination={false} scroll={{ x: true }} dataSource={rows} columns={fields.map(field => ({ title: field.replaceAll('_', ' '), dataIndex: field, render: (value: unknown) => value == null ? 'Unknown' : typeof value === 'number' ? Number.isInteger(value) ? value : value.toFixed(3) : String(value) }))} /> : <Spin />}
  </Card>;
}
