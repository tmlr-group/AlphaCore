import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Input,
  InputNumber,
  Select,
  Space,
  Table,
  Tag,
} from "antd";
import { operation } from "./client";
import type { Revision } from "./client";
import { useWorkspace } from "./useWorkspace";
type Activation = Revision<{
  rule_id: string;
  rule_version: number;
  state: string;
  mode: string;
  reserved_calls: number;
  max_calls: number;
  admitted_evaluations: number;
  max_evaluations: number;
  reserved_estimated_usd: string;
  execution_ids: string[];
  pending: object | null;
}>;
export default function EvaluationLifecycle({
  ruleId,
  version,
  isModel,
  onExecution,
}: {
  ruleId: string;
  version: number;
  isModel: boolean;
  onExecution: (execution: {
    id: string;
    status: string;
    name: string;
  }) => void;
}) {
  const { allowed } = useWorkspace();
  const [rows, setRows] = useState<Activation[]>([]),
    [mode, setMode] = useState("backfill"),
    [calls, setCalls] = useState(1),
    [limit, setLimit] = useState(100),
    [dispatch, setDispatch] = useState(false),
    [price, setPrice] = useState("");
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [refresh, setRefresh] = useState(0),
    [result, setResult] = useState<unknown>(null);
  useEffect(() => {
    const c = new AbortController();
    operation<Activation[]>("evaluation.activations", {}, c.signal)
      .then(setRows)
      .catch((e) => {
        if (!c.signal.aborted) setError(String(e));
      });
    return () => c.abort();
  }, [refresh]);
  async function act(name: string, args: object) {
    setBusy(true);
    setError("");
    try {
      const value = await operation<{
        execution?: { id: string; status: string; name: string };
      }>(name, { ...args, request_id: crypto.randomUUID() });
      setResult(value);
      if (value.execution) onExecution(value.execution);
      setRefresh((n) => n + 1);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card title="Evaluator lifecycle" size="small">
      <Space orientation="vertical" style={{ width: "100%" }}>
        {error && <Alert type="error" title={error} />}
        <Alert
          type="info"
          title="Live activation selects future committed samples. Backfill includes existing samples. Lifetime reservations survive restart; failed or unknown calls are not automatically retried. Polling is enabled separately by the server operator."
        />
        <Space wrap>
          <Select
            aria-label="Evaluator activation mode"
            value={mode}
            onChange={setMode}
            options={[
              { value: "backfill", label: "Historical backfill" },
              { value: "live", label: "Future live samples" },
            ]}
            style={{ width: 210 }}
          />
          <InputNumber
            aria-label="Lifetime evaluator sample limit"
            value={limit}
            min={1}
            max={1000}
            onChange={(n) => setLimit(n ?? 1)}
            addonBefore="Samples"
          />
          {isModel && (
            <>
              <InputNumber
                aria-label="Lifetime evaluator call limit"
                value={calls}
                min={1}
                max={100}
                onChange={(n) => setCalls(n ?? 1)}
                addonBefore="Calls"
              />
              <Checkbox
                checked={dispatch}
                onChange={(e) => setDispatch(e.target.checked)}
              >
                Dispatch within this budget
              </Checkbox>
            </>
          )}
        </Space>
        {isModel && (
          <Input
            aria-label="Evaluator price budget JSON"
            placeholder={
              'Optional {"catalog_id":"local","version":1,"max_estimated_usd":"1.00"}'
            }
            value={price}
            onChange={(e) => setPrice(e.target.value)}
          />
        )}
        <Space wrap>
          <Button
            disabled={
              busy || !ruleId || !version || !allowed("evaluation.activate")
            }
            onClick={() => {
              let priceBudget = null;
              try {
                priceBudget = price ? JSON.parse(price) : null;
              } catch (e) {
                setError(String(e));
                return;
              }
              act("evaluation.activate", {
                rule_id: ruleId,
                version,
                mode,
                max_evaluations: limit,
                max_calls: isModel ? calls : 0,
                limits: isModel
                  ? {
                      max_calls: calls,
                      max_output_tokens: 128,
                      deadline_seconds: 120,
                    }
                  : null,
                price_budget: priceBudget,
                dispatch: isModel && dispatch,
              });
            }}
          >
            Activate evaluator lifecycle
          </Button>
          <Button disabled={busy} onClick={() => setRefresh((n) => n + 1)}>
            Refresh evaluator lifecycles
          </Button>
        </Space>
        <Table<Activation>
          rowKey="id"
          dataSource={rows}
          size="small"
          pagination={{ pageSize: 5 }}
          scroll={{ x: 850 }}
          columns={[
            {
              title: "Rule",
              render: (_, row) =>
                `${row.content.rule_id} v${row.content.rule_version}`,
            },
            { title: "Mode", render: (_, row) => row.content.mode },
            {
              title: "State",
              render: (_, row) => <Tag>{row.content.state}</Tag>,
            },
            {
              title: "Admitted samples",
              render: (_, row) =>
                `${row.content.admitted_evaluations} / ${row.content.max_evaluations}`,
            },
            {
              title: "Reserved calls",
              render: (_, row) =>
                `${row.content.reserved_calls} / ${row.content.max_calls}`,
            },
            {
              title: "Reserved estimate USD",
              render: (_, row) => row.content.reserved_estimated_usd,
            },
            {
              title: "Actions",
              render: (_, row) => (
                <Space>
                  <Button
                    disabled={busy || !allowed("evaluation.step")}
                    onClick={() =>
                      act("evaluation.step", { activation_id: row.id })
                    }
                  >
                    Advance evaluator lifecycle
                  </Button>
                  <Button
                    disabled={
                      busy ||
                      row.content.state === "retired" ||
                      !allowed("evaluation.activation_state")
                    }
                    onClick={() =>
                      act("evaluation.activation_state", {
                        activation_id: row.id,
                        state:
                          row.content.state === "active" ? "paused" : "active",
                      })
                    }
                  >
                    {row.content.state === "active"
                      ? "Pause evaluator"
                      : "Resume evaluator"}
                  </Button>
                  <Button
                    disabled={
                      busy ||
                      row.content.state === "retired" ||
                      !allowed("evaluation.activation_state")
                    }
                    onClick={() =>
                      act("evaluation.activation_state", {
                        activation_id: row.id,
                        state: "retired",
                      })
                    }
                  >
                    Retire evaluator
                  </Button>
                  <Button
                    disabled={
                      busy ||
                      row.content.state === "active" ||
                      !row.content.pending ||
                      !allowed("evaluation.abandon_pending")
                    }
                    onClick={() =>
                      act("evaluation.abandon_pending", {
                        activation_id: row.id,
                      })
                    }
                  >
                    Abandon paused reservation
                  </Button>
                </Space>
              ),
            },
          ]}
        />
        {result != null && (
          <pre
            style={{
              maxHeight: 280,
              overflow: "auto",
              whiteSpace: "pre-wrap",
              overflowWrap: "anywhere",
            }}
          >
            {JSON.stringify(result, null, 2)}
          </pre>
        )}
      </Space>
    </Card>
  );
}
