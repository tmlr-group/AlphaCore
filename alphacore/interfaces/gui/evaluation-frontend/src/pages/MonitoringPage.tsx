import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Col,
  Empty,
  Input,
  InputNumber,
  List,
  Radio,
  Row,
  Select,
  Space,
  Statistic,
  Table,
  Tabs,
  Tag,
  Typography,
} from "antd";
import { Column, Line } from "@ant-design/charts";
import { listRuns } from "../api";
import { downloadJson, mutation, operation } from "../workspace/client";
import type { Revision } from "../workspace/client";
import type { Source } from "../research/model";
import { useWorkspace } from "../workspace/useWorkspace";

type Query = {
  population: string;
  metric: string;
  aggregation: string;
  run_ids: string[];
  rubric_id: string | null;
  dimension: string | null;
  filters: Record<string, string>;
  breakdown: string | null;
  time_basis: string;
  from_time: string | null;
  to_time: string | null;
  limit: number;
};
type Fact = {
  source:
    | Source
    | { execution_id: string; request_id: string }
    | { decision_id: string };
  related_cases?: { id: string; version: number; name: string }[];
  related_experiments?: { id: string; version: number; name: string }[];
  value: number | null;
  [key: string]: unknown;
};
type Metrics = {
  query: Query;
  values: {
    group: string;
    value: number | null;
    denominator: number;
    measured: number;
  }[];
  coverage: Record<string, unknown>;
  state: string;
  sources: Fact[];
  truncated: boolean;
  snapshot_sha256: string;
};
type Widget = { key: string; name: string; query: Query; view: string };
type Dashboard = {
  schema: string;
  name: string;
  widgets: Widget[];
  layout: string[];
};
type Delivery = {
  id: string;
  kind: string;
  status: string;
  event: Record<string, unknown>;
  receipt?: unknown;
};
const initial: Query = {
  population: "run_samples",
  metric: "score",
  aggregation: "mean",
  run_ids: [],
  rubric_id: null,
  dimension: null,
  filters: {},
  breakdown: "run",
  time_basis: "execution",
  from_time: null,
  to_time: null,
  limit: 1000,
};
const metrics: Record<string, string[]> = {
  run_samples: ["score", "accuracy", "seconds", "output_tokens"],
  review_scores: ["value"],
  studio_calls: ["seconds", "input_tokens", "output_tokens", "calls"],
  evaluator_scores: ["value"],
  gate_decisions: ["pass", "coverage", "decisions"],
};
const sourceUrl = (source: Fact["source"]) =>
  "run_id" in source
    ? `/research?${new URLSearchParams({ run: source.run_id, source: JSON.stringify(source) })}`
    : "decision_id" in source
      ? `/studio?${new URLSearchParams({ tab: "experiments", decision: source.decision_id })}`
      : `/studio?${new URLSearchParams({ tab: "trials", execution: source.execution_id })}`;

function ResultView({
  result,
  view,
  onSelect,
}: {
  result: Metrics;
  view: string;
  onSelect: (fact: Fact) => void;
}) {
  const [group, setGroup] = useState<{ snapshot: string; name: string } | null>(
    null,
  );
  const activeGroup =
    group?.snapshot === result.snapshot_sha256 ? group.name : null;
  const selectGroup = (name: string) =>
    setGroup({ snapshot: result.snapshot_sha256, name });
  const sources =
    activeGroup == null
      ? result.sources
      : result.sources.filter(
          (row) =>
            String(
              result.query.breakdown ? row[result.query.breakdown] : "all",
            ) === activeGroup,
        );
  const data = result.values.filter((v) => v.value !== null);
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Space wrap>
        <Tag color={result.state === "complete" ? "green" : "orange"}>
          {result.state.replaceAll("_", " ")}
        </Tag>
        {Object.entries(result.coverage).map(([k, v]) => (
          <Typography.Text key={k}>
            {k.replaceAll("_", " ")}: {v === null ? "unavailable" : String(v)}
          </Typography.Text>
        ))}
      </Space>
      {!data.length ? (
        <Empty description="No measured data in this population and time window" />
      ) : view === "bar" ? (
        <Column
          key={result.snapshot_sha256}
          data={data}
          xField="group"
          yField="value"
          height={260}
          onReady={(chart) =>
            chart.on(
              "element:click",
              (event: { data?: { data?: { group?: unknown } } }) => {
                const clicked = event.data?.data?.group;
                if (typeof clicked === "string") selectGroup(clicked);
              },
            )
          }
        />
      ) : view === "line" ? (
        <Line
          key={result.snapshot_sha256}
          data={data}
          xField="group"
          yField="value"
          height={260}
          onReady={(chart) =>
            chart.on(
              "element:click",
              (event: { data?: { data?: { group?: unknown } } }) => {
                const clicked = event.data?.data?.group;
                if (typeof clicked === "string") selectGroup(clicked);
              },
            )
          }
        />
      ) : view === "pulse" ? (
        <Row gutter={[16, 16]}>
          {data.map((d) => (
            <Col key={d.group}>
              <Statistic title={d.group} value={d.value!} precision={3} />
            </Col>
          ))}
        </Row>
      ) : (
        <Table
          size="small"
          rowKey="group"
          dataSource={result.values}
          pagination={false}
          scroll={{ x: 600 }}
          columns={["group", "value", "denominator", "measured"].map((k) => ({
            title: k,
            dataIndex: k,
            render: (v) => (v === null ? "Unavailable" : String(v)),
          }))}
        />
      )}
      <Typography.Text type="secondary">
        Checked source observations
        {result.truncated ? " · source preview is truncated" : ""}
      </Typography.Text>
      <Space wrap>
        {data.map((row) => (
          <Button key={row.group} onClick={() => selectGroup(row.group)}>
            Inspect group: {row.group}
          </Button>
        ))}
        {activeGroup != null && (
          <Button onClick={() => setGroup(null)}>Show all groups</Button>
        )}
      </Space>
      <Table
        size="small"
        rowKey={(_, i) => String(i)}
        dataSource={sources}
        pagination={{ pageSize: 8 }}
        scroll={{ x: 500 }}
        rowSelection={{ type: "radio", onSelect }}
        columns={[
          {
            title: "Source",
            render: (_, row: Fact) => (
              <Link to={sourceUrl(row.source)}>
                {"run_id" in row.source
                  ? `${row.source.run_id} · row ${row.source.line}`
                  : "decision_id" in row.source
                    ? `Gate ${row.source.decision_id.slice(0, 12)}`
                    : row.source.request_id}
              </Link>
            ),
          },
          {
            title: "Value",
            dataIndex: "value",
            render: (v) => (v === null ? "Unavailable" : String(v)),
          },
          {
            title: "Cases and experiments",
            render: (_, row: Fact) => (
              <Space wrap>
                {row.related_cases?.map((item) => (
                  <Link
                    key={item.id + item.version}
                    to={`/research?${new URLSearchParams({ workspace_tab: "cases", case: item.id, case_version: String(item.version) })}`}
                  >
                    {item.name} · v{item.version}
                  </Link>
                ))}
                {row.related_experiments?.map((item) => (
                  <Link
                    key={item.id}
                    to={`/studio?${new URLSearchParams({ tab: "experiments", experiment: item.id })}`}
                  >
                    {item.name}
                  </Link>
                ))}
              </Space>
            ),
          },
        ]}
      />
    </Space>
  );
}

function DashboardWidget({ widget }: { widget: Widget }) {
  const [result, setResult] = useState<Metrics | null>(null);
  const [error, setError] = useState("");
  const [view, setView] = useState(widget.view);
  useEffect(() => {
    const c = new AbortController();
    operation<Metrics>("metrics.query", { query: widget.query }, c.signal)
      .then(setResult)
      .catch((e) => {
        if (!c.signal.aborted) setError(String(e));
      });
    return () => c.abort();
  }, [widget]);
  return (
    <Card
      title={widget.name}
      extra={
        <Select
          value={view}
          options={["table", "bar", "line", "pulse"].map((v) => ({ value: v }))}
          onChange={setView}
        />
      }
    >
      {error && <Alert type="error" title={error} />}
      {result ? (
        <ResultView result={result} view={view} onSelect={() => {}} />
      ) : (
        !error && <Typography.Text>Querying selected evidence…</Typography.Text>
      )}
    </Card>
  );
}

export default function MonitoringPage() {
  const { allowed, error: accessError } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const [query, setQuery] = useState<Query>(() => {
    try {
      return params.has("query") ? JSON.parse(params.get("query")!) : initial;
    } catch {
      return initial;
    }
  });
  const [runs, setRuns] = useState<string[]>([]);
  const [result, setResult] = useState<Metrics | null>(null);
  const [selected, setSelected] = useState<Fact | null>(null);
  const [view, setView] = useState("table");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const queryController = useRef<AbortController | null>(null);
  const [dashboards, setDashboards] = useState<Revision<Dashboard>[]>([]);
  const [dashboard, setDashboard] = useState<Revision<Dashboard> | null>(null);
  const [dashboardId, setDashboardId] = useState("quality");
  const [dashboardName, setDashboardName] = useState("Quality dashboard");
  const [widgets, setWidgets] = useState<Widget[]>([]);
  const [alerts, setAlerts] = useState<Revision<Record<string, unknown>>[]>([]);
  const [inbox, setInbox] = useState<Delivery[]>([]);
  const [monitor, setMonitor] = useState<Record<string, unknown> | null>(null);
  const [ruleId, setRuleId] = useState("quality-alert");
  const [warning, setWarning] = useState(0.5);
  const [threshold, setThreshold] = useState(1);
  const [comparison, setComparison] = useState("gt");
  const [windowSeconds, setWindowSeconds] = useState(3600);
  const [cooldown, setCooldown] = useState(300);
  const [renotify, setRenotify] = useState(3600);
  const [noData, setNoData] = useState(true);
  const [windowEnd, setWindowEnd] = useState(new Date().toISOString());
  const [lastEvaluation, setLastEvaluation] = useState<Record<
    string,
    unknown
  > | null>(null);
  const refresh = useCallback(async (signal?: AbortSignal) => {
    const [d, a, i, m] = await Promise.all([
      operation<Revision<Dashboard>[]>("dashboard.list", {}, signal),
      operation<Revision<Record<string, unknown>>[]>("alert.list", {}, signal),
      operation<Delivery[]>("inbox.list", {}, signal),
      operation<Record<string, unknown>>("monitor.status", {}, signal),
    ]);
    setDashboards(d);
    setAlerts(a);
    setInbox(i);
    setMonitor(m);
  }, []);
  useEffect(() => {
    const c = new AbortController();
    refresh(c.signal).catch((e) => {
      if (!c.signal.aborted) setError(String(e));
    });
    listRuns()
      .then((r) => setRuns(r.map((v) => v.run_id)))
      .catch((e) => setError(String(e)));
    return () => {
      c.abort();
      queryController.current?.abort();
    };
  }, [refresh]);
  const patch = (value: Partial<Query>) => {
    setQuery((q) => ({ ...q, ...value }));
    setResult(null);
    setSelected(null);
  };
  async function act(action: () => Promise<unknown>) {
    setError("");
    setBusy(true);
    try {
      await action();
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function runQuery() {
    queryController.current?.abort();
    const c = new AbortController();
    queryController.current = c;
    setError("");
    setBusy(true);
    setResult(null);
    setSelected(null);
    setParams({ query: JSON.stringify(query) });
    try {
      const r = await operation<Metrics>("metrics.query", { query }, c.signal);
      if (!c.signal.aborted) setResult(r);
    } catch (e) {
      if (!c.signal.aborted) setError(String(e));
    } finally {
      if (!c.signal.aborted) setBusy(false);
    }
  }
  const explorer = (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Card title="Metric population">
        <Space orientation="vertical" style={{ width: "100%" }}>
          <Space wrap>
            <Select
              aria-label="Metric population"
              value={query.population}
              options={[
                { value: "run_samples", label: "Run samples" },
                { value: "review_scores", label: "Accepted reviews" },
                { value: "studio_calls", label: "Studio model calls" },
                { value: "evaluator_scores", label: "Evaluator scores" },
                { value: "gate_decisions", label: "Recorded gate decisions" },
              ]}
              onChange={(population) =>
                patch({
                  population,
                  metric: metrics[population][0],
                  aggregation: "mean",
                })
              }
            />
            <Select
              aria-label="Metric"
              value={query.metric}
              options={metrics[query.population]?.map((v) => ({
                value: v,
                label: v.replaceAll("_", " "),
              }))}
              onChange={(metric) =>
                patch({
                  metric,
                  aggregation: metric === "accuracy" ? "rate" : "mean",
                })
              }
            />
            <Select
              aria-label="Aggregation"
              value={query.aggregation}
              disabled={query.metric === "accuracy"}
              options={(query.metric === "accuracy"
                ? ["rate"]
                : ["mean", "sum", "count"]
              ).map((v) => ({ value: v }))}
              onChange={(aggregation) => patch({ aggregation })}
            />
            <Select
              aria-label="Metric breakdown"
              value={query.breakdown ?? "none"}
              options={[
                "none",
                "run",
                "agent",
                "environment",
                "release",
                "day",
                "evaluator",
                "gate",
                "state",
              ].map((v) => ({ value: v }))}
              onChange={(v) => patch({ breakdown: v === "none" ? null : v })}
            />
          </Space>
          <Select
            mode="multiple"
            aria-label="Metric runs"
            placeholder="Saved runs"
            value={query.run_ids}
            options={runs.map((value) => ({ value }))}
            onChange={(run_ids) => patch({ run_ids })}
            style={{ width: "100%" }}
          />
          {["review_scores", "evaluator_scores"].includes(query.population) && (
            <Space>
              <Input
                aria-label="Rubric ID"
                placeholder="Exact rubric ID"
                value={query.rubric_id ?? ""}
                onChange={(e) => patch({ rubric_id: e.target.value })}
              />
              <Input
                aria-label="Score dimension"
                placeholder="Dimension"
                value={query.dimension ?? ""}
                onChange={(e) => patch({ dimension: e.target.value })}
              />
            </Space>
          )}
          <Row gutter={[12, 12]}>
            {["agent", "environment", "release", "task_id"].map((k) => (
              <Col xs={12} md={6} key={k}>
                <Input
                  aria-label={`Filter ${k}`}
                  placeholder={`Filter ${k.replaceAll("_", " ")}`}
                  value={query.filters[k] ?? ""}
                  onChange={(e) => {
                    const filters = { ...query.filters };
                    if (e.target.value) filters[k] = e.target.value;
                    else delete filters[k];
                    patch({ filters });
                  }}
                />
              </Col>
            ))}
          </Row>
          <Space wrap>
            <Select
              aria-label="Time basis"
              value={query.time_basis}
              options={["execution", "recorded", "accepted"].map((v) => ({
                value: v,
                label: `${v} time`,
              }))}
              onChange={(time_basis) => patch({ time_basis })}
            />
            <Input
              aria-label="From time"
              placeholder="From · ISO timestamp with timezone"
              value={query.from_time ?? ""}
              onChange={(e) => patch({ from_time: e.target.value || null })}
              style={{ width: 280 }}
            />
            <Input
              aria-label="To time"
              placeholder="To · ISO timestamp with timezone"
              value={query.to_time ?? ""}
              onChange={(e) => patch({ to_time: e.target.value || null })}
              style={{ width: 280 }}
            />
            <Button
              type="primary"
              disabled={!allowed("metrics.query")}
              loading={busy}
              onClick={runQuery}
            >
              Query evidence
            </Button>
            <Button
              onClick={() => {
                queryController.current?.abort();
                setBusy(false);
                setError(
                  "Query cancelled. Run it again to refresh the result.",
                );
              }}
            >
              Cancel query
            </Button>
          </Space>
        </Space>
      </Card>
      {result && (
        <Card
          title="Checked metric result"
          extra={
            <Space wrap>
              <Radio.Group
                value={view}
                options={["table", "bar", "line", "pulse"]}
                optionType="button"
                onChange={(e) => setView(e.target.value)}
              />
              <Button
                onClick={() => downloadJson("metric-snapshot.json", result)}
              >
                Export result
              </Button>
              <Button
                disabled={!allowed("dashboard.save")}
                onClick={() =>
                  setWidgets((w) => [
                    ...w,
                    {
                      key: crypto.randomUUID(),
                      name: `${query.metric} · ${query.population}`,
                      query: result.query,
                      view,
                    },
                  ])
                }
              >
                Add widget
              </Button>
            </Space>
          }
        >
          <ResultView result={result} view={view} onSelect={setSelected} />
          {selected && (
            <Alert
              type="info"
              title={
                <Link to={sourceUrl(selected.source)}>
                  Open selected source for review
                </Link>
              }
            />
          )}
        </Card>
      )}
    </Space>
  );
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Typography.Title level={2}>Monitoring</Typography.Title>
      {(error || accessError) && (
        <Alert
          type="error"
          title={error || accessError}
          closable
          onClose={() => setError("")}
        />
      )}
      <Tabs
        items={[
          { key: "explore", label: "Explore and Pulse", children: explorer },
          {
            key: "dashboards",
            label: "Dashboards",
            children: (
              <Space orientation="vertical" style={{ width: "100%" }}>
                <Card title="Portable dashboard">
                  <Space orientation="vertical" style={{ width: "100%" }}>
                    <Select
                      aria-label="Saved dashboard"
                      placeholder="Select dashboard"
                      options={dashboards.map((d) => ({
                        value: d.id,
                        label: `${d.content.name} · v${d.version}`,
                      }))}
                      onChange={(id) => {
                        const d = dashboards.find((v) => v.id === id)!;
                        setDashboard(d);
                        setDashboardId(d.id);
                        setDashboardName(d.content.name);
                        setWidgets(
                          d.content.layout.map((key) =>
                            d.content.widgets.find((w) => w.key === key)!,
                          ),
                        );
                      }}
                      style={{ width: "100%" }}
                    />
                    <Space wrap>
                      <Input
                        aria-label="Dashboard ID"
                        value={dashboardId}
                        onChange={(e) => {
                          setDashboardId(e.target.value);
                          setDashboard(null);
                        }}
                      />
                      <Input
                        aria-label="Dashboard name"
                        value={dashboardName}
                        onChange={(e) => setDashboardName(e.target.value)}
                      />
                      <Button
                        disabled={!widgets.length || !allowed("dashboard.save")}
                        onClick={() =>
                          act(async () => {
                            setDashboard(
                              await mutation<Revision<Dashboard>>(
                                "dashboard.save",
                                {
                                  dashboard_id: dashboardId,
                                  expected_version: dashboard?.version ?? 0,
                                  content: {
                                    schema: "diana.dashboard.v1",
                                    name: dashboardName,
                                    widgets,
                                    layout: widgets.map((w) => w.key),
                                  },
                                },
                              ),
                            );
                          })
                        }
                      >
                        Save dashboard
                      </Button>
                      <Button
                        onClick={() => {
                          setDashboardId(`${dashboardId}-copy`);
                          setDashboard(null);
                        }}
                      >
                        Clone
                      </Button>
                      <Button
                        onClick={() =>
                          downloadJson(`${dashboardId}.json`, {
                            schema: "diana.dashboard.v1",
                            name: dashboardName,
                            widgets,
                            layout: widgets.map((w) => w.key),
                          })
                        }
                      >
                        Export dashboard
                      </Button>
                      <label>
                        Import JSON{" "}
                        <input
                          type="file"
                          accept=".json"
                          onChange={(e) => {
                            const f = e.target.files?.[0];
                            if (f)
                              act(async () => {
                                if (f.size > 1024 * 1024)
                                  throw new Error(
                                    "Dashboard file exceeds 1 MiB.",
                                  );
                                const d = JSON.parse(
                                  await f.text(),
                                ) as Dashboard;
                                if (
                                  d.schema !== "diana.dashboard.v1" ||
                                  !Array.isArray(d.widgets)
                                )
                                  throw new Error(
                                    "Unsupported dashboard format",
                                  );
                                setWidgets(
                                  d.layout.map((k) =>
                                    d.widgets.find((w) => w.key === k)!,
                                  ),
                                );
                                setDashboardName(d.name);
                                setDashboard(null);
                                setDashboardId("imported-dashboard");
                              });
                          }}
                        />
                      </label>
                    </Space>
                    <List
                      dataSource={widgets}
                      renderItem={(w, index) => (
                        <List.Item
                          actions={[
                            <Button
                              key="up"
                              disabled={index === 0}
                              onClick={() =>
                                setWidgets((old) => {
                                  const copy = [...old];
                                  [copy[index - 1], copy[index]] = [
                                    copy[index],
                                    copy[index - 1],
                                  ];
                                  return copy;
                                })
                              }
                            >
                              Move up
                            </Button>,
                            <Button
                              key="remove"
                              onClick={() =>
                                setWidgets((old) =>
                                  old.filter((v) => v.key !== w.key),
                                )
                              }
                            >
                              Remove
                            </Button>,
                          ]}
                        >
                          {w.name}
                        </List.Item>
                      )}
                    />
                  </Space>
                </Card>
                {widgets.map((w) => (
                  <DashboardWidget key={w.key} widget={w} />
                ))}
              </Space>
            ),
          },
          {
            key: "alerts",
            label: "Alerts and inbox",
            children: (
              <Space orientation="vertical" style={{ width: "100%" }}>
                <Card title="Create an alert from the current metric query">
                  <Space orientation="vertical" style={{ width: "100%" }}>
                    <Input
                      aria-label="Alert ID"
                      value={ruleId}
                      onChange={(e) => setRuleId(e.target.value)}
                    />
                    <Space wrap>
                      <Select
                        aria-label="Alert comparison"
                        value={comparison}
                        options={[
                          { value: "gt", label: "Greater than" },
                          { value: "lt", label: "Less than" },
                        ]}
                        onChange={setComparison}
                      />
                      <Typography.Text>Warning</Typography.Text>
                      <InputNumber
                        aria-label="Warning threshold"
                        value={warning}
                        onChange={(n) => setWarning(n ?? 0)}
                      />
                      <Typography.Text>Alert</Typography.Text>
                      <InputNumber
                        aria-label="Alert threshold"
                        value={threshold}
                        onChange={(n) => setThreshold(n ?? 0)}
                      />
                    </Space>
                    <Space wrap>
                      <Typography.Text>Window (s)</Typography.Text>
                      <InputNumber
                        aria-label="Alert window seconds"
                        min={1}
                        value={windowSeconds}
                        onChange={(n) => setWindowSeconds(n ?? 3600)}
                      />
                      <Typography.Text>Cooldown (s)</Typography.Text>
                      <InputNumber
                        aria-label="Alert cooldown seconds"
                        min={0}
                        value={cooldown}
                        onChange={(n) => setCooldown(n ?? 0)}
                      />
                      <Typography.Text>Renotify (s)</Typography.Text>
                      <InputNumber
                        aria-label="Alert renotify seconds"
                        min={0}
                        value={renotify}
                        onChange={(n) => setRenotify(n ?? 0)}
                      />
                      <Checkbox
                        checked={noData}
                        onChange={(e) => setNoData(e.target.checked)}
                      >
                        Notify on no data
                      </Checkbox>
                    </Space>
                    <Typography.Text>
                      Default action: local inbox. Configure external
                      destinations on the server before admitting a separate
                      delivery.
                    </Typography.Text>
                    <Button
                      disabled={!allowed("alert.save")}
                      onClick={() =>
                        act(async () => {
                          const existing = alerts.find((a) => a.id === ruleId);
                          await mutation("alert.save", {
                            alert_id: ruleId,
                            expected_version: existing?.version ?? 0,
                            content: {
                              name: ruleId,
                              query: { ...query, breakdown: null },
                              comparison,
                              warning,
                              alert: threshold,
                              window_seconds: windowSeconds,
                              cooldown_seconds: cooldown,
                              renotify_seconds: renotify,
                              no_data: noData ? "notify" : "ignore",
                              enabled: true,
                              action: { type: "inbox", destination: null },
                            },
                          });
                        })
                      }
                    >
                      Save alert
                    </Button>
                    <Input
                      aria-label="Alert evaluation window end"
                      value={windowEnd}
                      onChange={(e) => setWindowEnd(e.target.value)}
                    />
                    <List
                      dataSource={alerts}
                      renderItem={(a) => (
                        <List.Item
                          actions={[
                            <Button
                              key="preview"
                              disabled={!allowed("alert.evaluate")}
                              onClick={() =>
                                act(async () =>
                                  setLastEvaluation(
                                    await mutation("alert.evaluate", {
                                      alert_id: a.id,
                                      version: a.version,
                                      window_end: windowEnd,
                                    }),
                                  ),
                                )
                              }
                            >
                              Evaluate window
                            </Button>,
                          ]}
                        >
                          {String(a.content.name)} · v{a.version}
                        </List.Item>
                      )}
                    />
                    {lastEvaluation && (
                      <pre
                        style={{
                          whiteSpace: "pre-wrap",
                          overflowWrap: "anywhere",
                        }}
                      >
                        {JSON.stringify(lastEvaluation, null, 2)}
                      </pre>
                    )}
                  </Space>
                </Card>
                <Card title="Durable local inbox">
                  {monitor && (
                    <Typography.Paragraph>
                      Alert poller: <Tag>{String(monitor.state)}</Tag>
                      {monitor.interval_seconds
                        ? `every ${monitor.interval_seconds} seconds`
                        : "manual evaluation"}
                    </Typography.Paragraph>
                  )}
                  <List
                    dataSource={inbox}
                    renderItem={(d) => (
                      <List.Item
                        actions={[
                          <Button
                            key="deliver"
                            disabled={
                              !allowed("delivery.send") ||
                              d.status !== "pending"
                            }
                            onClick={() =>
                              act(async () => {
                                await mutation("delivery.send", {
                                  delivery_id: d.id,
                                });
                              })
                            }
                          >
                            Deliver
                          </Button>,
                          <Button
                            key="reconcile"
                            disabled={!allowed("delivery.reconcile")}
                            onClick={() =>
                              act(async () => {
                                await mutation("delivery.reconcile", {
                                  delivery_id: d.id,
                                });
                              })
                            }
                          >
                            Reconcile
                          </Button>,
                        ]}
                      >
                        <List.Item.Meta
                          title={
                            <Space>
                              <Tag>{d.kind}</Tag>
                              <Tag>{d.status}</Tag>
                            </Space>
                          }
                          description={
                            <pre
                              style={{
                                whiteSpace: "pre-wrap",
                                overflowWrap: "anywhere",
                              }}
                            >
                              {JSON.stringify(d.event)}
                            </pre>
                          }
                        />
                      </List.Item>
                    )}
                  />
                </Card>
              </Space>
            ),
          },
        ]}
      />
    </Space>
  );
}
