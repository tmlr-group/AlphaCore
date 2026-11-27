import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Input,
  InputNumber,
  List,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import { downloadJson, mutation, operation } from "./client";
import type { Revision } from "./client";
import { useWorkspace } from "./useWorkspace";
import { listRuns } from "../api";
import EvaluationLifecycle from "./EvaluationLifecycle";

type Rubric = {
  id: string;
  name: string;
  dimensions: { name: string; type: string }[];
};
type Definition = {
  name: string;
  kind: string;
  input_scope: string;
  rubric_id: string;
  dimension: string;
  protocol: { dataset_revision: string; answer_type: string; scope: string };
  program: string | { operator: string; argument: string | null };
  connection: { id: string; version: number } | null;
};
type Rule = {
  name: string;
  evaluator: { id: string; version: number };
  run_ids: string[];
  filters: object;
  sampling: { rate: number; seed: string };
  limit: number;
  max_calls: number;
  enabled: boolean;
};
type Score = Revision<{
  source: { run_id: string };
  dimension: string;
  score: { state: string; value?: unknown; error?: string };
  state: string;
  input_scope: string;
}>;
type Execution = {
  id: string;
  status: string;
  name: string;
  error?: { message: string };
};
const empty: Definition = {
  name: "Answer completeness",
  kind: "builtin",
  input_scope: "observation",
  rubric_id: "",
  dimension: "",
  protocol: {
    dataset_revision: "",
    answer_type: "exactMatch",
    scope: "development",
  },
  program: { operator: "nonempty", argument: null },
  connection: null,
};
export default function StudioEvaluations() {
  const { allowed, error: accessError } = useWorkspace();
  const [rubrics, setRubrics] = useState<Rubric[]>([]);
  const [definitions, setDefinitions] = useState<Revision<Definition>[]>([]);
  const [rules, setRules] = useState<Revision<Rule>[]>([]);
  const [scores, setScores] = useState<Score[]>([]);
  const [connections, setConnections] = useState<Revision<{ name: string }>[]>(
    [],
  );
  const [runs, setRuns] = useState<string[]>([]);
  const [definition, setDefinition] = useState<Definition>(empty);
  const [identity, setIdentity] = useState("completeness");
  const [version, setVersion] = useState(0);
  const [ruleId, setRuleId] = useState("selected-samples");
  const [selectedDefinition, setSelectedDefinition] = useState("");
  const [selectedRuns, setSelectedRuns] = useState<string[]>([]);
  const [rate, setRate] = useState(1);
  const [seed, setSeed] = useState("fixed-seed");
  const [limit, setLimit] = useState(100);
  const [maxCalls, setMaxCalls] = useState(1);
  const [preview, setPreview] = useState<Record<string, unknown> | null>(null);
  const [execution, setExecution] = useState<Execution | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [left, setLeft] = useState<string[]>([]);
  const [right, setRight] = useState<string[]>([]);
  const [analysis, setAnalysis] = useState<Record<string, unknown> | null>(
    null,
  );
  const [calibration, setCalibration] = useState("");
  const refresh = useCallback(async (signal?: AbortSignal) => {
    const [r, d, q, s, c] = await Promise.all([
      operation<Rubric[]>("list_rubrics", {}, signal),
      operation<Revision<Definition>[]>("evaluator.list", {}, signal),
      operation<Revision<Rule>[]>("evaluation.rules", {}, signal),
      operation<Score[]>("evaluation.scores", {}, signal),
      operation<Revision<{ name: string }>[]>("connections.list", {}, signal),
    ]);
    setRubrics(r);
    setDefinitions(d);
    setRules(q);
    setScores(s);
    setConnections(c);
  }, []);
  useEffect(() => {
    const c = new AbortController();
    refresh(c.signal).catch((e) => {
      if (!c.signal.aborted) setError(String(e));
    });
    listRuns()
      .then((r) => setRuns(r.map((v) => v.run_id)))
      .catch((e) => setError(String(e)));
    return () => c.abort();
  }, [refresh]);
  const activeId = execution?.id;
  const activeStatus = execution?.status;
  useEffect(() => {
    if (!activeId) return;
    const c = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const value = await operation<Execution>(
          "execution.get",
          { execution_id: activeId },
          c.signal,
        );
        if (c.signal.aborted) return;
        setExecution(value);
        if (["queued", "running"].includes(value.status))
          timer = setTimeout(poll, 600);
        else await refresh(c.signal);
      } catch (e) {
        if (!c.signal.aborted) setError(String(e));
      }
    }
    poll();
    return () => {
      c.abort();
      clearTimeout(timer);
    };
  }, [activeId, activeStatus, refresh]);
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
  const currentRule = rules.find((r) => r.id === ruleId);
  const scoreOptions = scores.map((s) => ({
    value: s.id,
    label: `${s.content.source.run_id} · ${s.content.dimension}: ${s.content.score.state === "present" ? JSON.stringify(s.content.score.value) : s.content.score.state}`,
  }));
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      {(error || accessError) && (
        <Alert type="error" title={error || accessError} />
      )}
      <EvaluationLifecycle
        ruleId={currentRule?.id ?? ""}
        version={currentRule?.version ?? 0}
        isModel={
          definitions.find(
            (row) => row.id === currentRule?.content.evaluator.id,
          )?.content.kind === "llm"
        }
        onExecution={setExecution}
      />
      <Card title="Versioned evaluator">
        <Space orientation="vertical" style={{ width: "100%" }}>
          <Select
            aria-label="Saved evaluator"
            placeholder="Select saved definition"
            options={definitions.map((d) => ({
              value: d.id,
              label: `${d.content.name} · v${d.version}`,
            }))}
            onChange={(id) => {
              const d = definitions.find((v) => v.id === id)!;
              setIdentity(d.id);
              setDefinition(d.content);
              setVersion(d.version);
            }}
            style={{ width: "100%" }}
          />
          <Space wrap>
            <Input
              aria-label="Evaluator ID"
              value={identity}
              onChange={(e) => {
                setIdentity(e.target.value);
                setVersion(0);
              }}
            />
            <Input
              aria-label="Evaluator name"
              value={definition.name}
              onChange={(e) =>
                setDefinition({ ...definition, name: e.target.value })
              }
            />
            <Select
              aria-label="Evaluator kind"
              value={definition.kind}
              options={[
                { value: "builtin", label: "Bounded deterministic function" },
                { value: "decision", label: "Typed JSON decision" },
                { value: "llm", label: "Budgeted model judge" },
              ]}
              onChange={(kind) =>
                setDefinition({
                  ...definition,
                  kind,
                  program:
                    kind === "llm"
                      ? "Assess whether the public solver answer is nonempty. Return JSON only."
                      : {
                          operator:
                            kind === "decision" ? "json_pointer" : "nonempty",
                          argument: kind === "decision" ? "/result" : null,
                        },
                  connection: null,
                })
              }
            />
            <Select
              aria-label="Evaluator input scope"
              value={definition.input_scope}
              options={[
                { value: "observation", label: "One saved task sample" },
                { value: "trajectory", label: "Public whole trajectory" },
              ]}
              onChange={(input_scope) =>
                setDefinition({ ...definition, input_scope })
              }
            />
          </Space>
          <Space wrap>
            <Select
              aria-label="Evaluator rubric"
              placeholder="Exact rubric"
              value={definition.rubric_id || undefined}
              options={rubrics.map((r) => ({ value: r.id, label: r.name }))}
              onChange={(rubric_id) =>
                setDefinition({ ...definition, rubric_id, dimension: "" })
              }
              style={{ minWidth: 220 }}
            />
            <Select
              aria-label="Evaluator dimension"
              placeholder="Typed dimension"
              value={definition.dimension || undefined}
              options={(
                rubrics.find((r) => r.id === definition.rubric_id)
                  ?.dimensions ?? []
              ).map((d) => ({ value: d.name, label: `${d.name} · ${d.type}` }))}
              onChange={(dimension) =>
                setDefinition({ ...definition, dimension })
              }
              style={{ minWidth: 210 }}
            />
          </Space>
          <Input
            aria-label="Evaluator dataset revision"
            placeholder="Immutable dataset Git revision (40 characters)"
            value={definition.protocol.dataset_revision}
            onChange={(e) =>
              setDefinition({
                ...definition,
                protocol: {
                  ...definition.protocol,
                  dataset_revision: e.target.value,
                },
              })
            }
          />
          <Space wrap>
            <Select
              aria-label="Evaluator answer type"
              value={definition.protocol.answer_type}
              options={["exactMatch", "multipleChoice"].map((value) => ({
                value,
              }))}
              onChange={(answer_type) =>
                setDefinition({
                  ...definition,
                  protocol: { ...definition.protocol, answer_type },
                })
              }
            />
            <Select
              aria-label="Evaluator protocol scope"
              value={definition.protocol.scope}
              options={["development", "calibration"].map((value) => ({
                value,
              }))}
              onChange={(scope) =>
                setDefinition({
                  ...definition,
                  protocol: { ...definition.protocol, scope },
                })
              }
            />
          </Space>
          {definition.kind === "llm" ? (
            <>
              <Input.TextArea
                aria-label="Model evaluator instructions"
                rows={4}
                value={String(definition.program)}
                onChange={(e) =>
                  setDefinition({ ...definition, program: e.target.value })
                }
              />
              <Select
                aria-label="Evaluator model connection"
                placeholder="Frozen connection"
                value={definition.connection?.id}
                options={connections.map((c) => ({
                  value: c.id,
                  label: c.content.name,
                }))}
                onChange={(id) =>
                  setDefinition({
                    ...definition,
                    connection: {
                      id,
                      version: connections.find((c) => c.id === id)!.version,
                    },
                  })
                }
                style={{ width: "100%" }}
              />
            </>
          ) : (
            <Space wrap>
              <Select
                aria-label="Deterministic evaluator function"
                value={
                  typeof definition.program === "string"
                    ? "nonempty"
                    : definition.program.operator
                }
                options={[
                  "nonempty",
                  "length",
                  "is_json",
                  "equals",
                  "contains",
                  "json_pointer",
                ].map((value) => ({ value }))}
                onChange={(operator) =>
                  setDefinition({
                    ...definition,
                    program: { operator, argument: null },
                  })
                }
              />
              <Input
                aria-label="Evaluator function argument"
                placeholder="Expected text or JSON pointer"
                value={
                  typeof definition.program === "string"
                    ? ""
                    : (definition.program.argument ?? "")
                }
                onChange={(e) =>
                  setDefinition({
                    ...definition,
                    program: {
                      operator:
                        typeof definition.program === "string"
                          ? "nonempty"
                          : definition.program.operator,
                      argument: e.target.value,
                    },
                  })
                }
              />
            </Space>
          )}
          <Button
            type="primary"
            disabled={!allowed("evaluator.save")}
            loading={busy}
            onClick={() =>
              act(async () => {
                const saved = await mutation<Revision<Definition>>(
                  "evaluator.save",
                  {
                    evaluator_id: identity,
                    expected_version: version,
                    content: definition,
                  },
                );
                setVersion(saved.version);
                setSelectedDefinition(saved.id);
              })
            }
          >
            Save evaluator version
          </Button>
        </Space>
      </Card>
      <Card title="Population, sampling and call admission">
        <Space orientation="vertical" style={{ width: "100%" }}>
          <Input
            aria-label="Evaluation rule ID"
            value={ruleId}
            onChange={(e) => setRuleId(e.target.value)}
          />
          <Select
            aria-label="Rule evaluator"
            placeholder="Evaluator definition"
            value={selectedDefinition || undefined}
            options={definitions.map((d) => ({
              value: d.id,
              label: `${d.content.name} · v${d.version}`,
            }))}
            onChange={setSelectedDefinition}
            style={{ width: "100%" }}
          />
          <Select
            mode="multiple"
            aria-label="Evaluation source runs"
            placeholder="Saved source runs"
            value={selectedRuns}
            options={runs.map((value) => ({ value }))}
            onChange={setSelectedRuns}
            style={{ width: "100%" }}
          />
          <Space wrap>
            <Typography.Text>Sample rate</Typography.Text>
            <InputNumber
              aria-label="Evaluator sampling rate"
              min={0}
              max={1}
              step={0.1}
              value={rate}
              onChange={(n) => setRate(n ?? 1)}
            />
            <Input
              aria-label="Evaluator sampling seed"
              value={seed}
              onChange={(e) => setSeed(e.target.value)}
            />
            <Typography.Text>Maximum selected samples</Typography.Text>
            <InputNumber
              aria-label="Evaluator volume limit"
              min={1}
              max={1000}
              value={limit}
              onChange={(n) => setLimit(n ?? 100)}
            />
            <Typography.Text>Maximum model calls</Typography.Text>
            <InputNumber
              aria-label="Evaluator call budget"
              min={0}
              max={100}
              value={maxCalls}
              onChange={(n) => setMaxCalls(n ?? 0)}
            />
          </Space>
          <Space wrap>
            <Button
              disabled={!allowed("evaluation.rule_save")}
              onClick={() =>
                act(async () => {
                  const d = definitions.find(
                    (v) => v.id === selectedDefinition,
                  );
                  if (!d) throw new Error("Select a saved evaluator.");
                  await mutation("evaluation.rule_save", {
                    rule_id: ruleId,
                    expected_version: currentRule?.version ?? 0,
                    content: {
                      name: ruleId,
                      evaluator: { id: d.id, version: d.version },
                      run_ids: selectedRuns,
                      filters: {},
                      sampling: { rate, seed },
                      limit,
                      max_calls: maxCalls,
                      enabled: true,
                    },
                  });
                })
              }
            >
              Save activated rule
            </Button>
            <Button
              disabled={!currentRule}
              onClick={() =>
                act(async () =>
                  setPreview(
                    await operation("evaluation.preview", {
                      rule_id: ruleId,
                      version: currentRule!.version,
                    }),
                  ),
                )
              }
            >
              Preview matching population
            </Button>
            <Button
              disabled={!currentRule || !allowed("evaluation.run")}
              onClick={() =>
                act(async () => {
                  const result = await mutation<{
                    execution: Execution | null;
                    preview: Record<string, unknown>;
                  }>("evaluation.run", {
                    rule_id: ruleId,
                    version: currentRule!.version,
                    limits: {
                      max_calls: Math.max(1, maxCalls),
                      max_output_tokens: 128,
                      deadline_seconds: 120,
                    },
                    mode: "backfill",
                    calibration_id: calibration || null,
                  });
                  setPreview(result.preview);
                  setExecution(result.execution);
                })
              }
            >
              Prepare evaluations
            </Button>
          </Space>
          {preview && (
            <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
              {JSON.stringify(preview, null, 2)}
            </pre>
          )}
          {execution && (
            <Space wrap>
              <Tag>{execution.status}</Tag>
              <Button
                disabled={
                  execution.status !== "prepared" || !allowed("execution.start")
                }
                onClick={() =>
                  act(async () => {
                    await mutation("execution.start", {
                      execution_id: execution.id,
                    });
                    setExecution(
                      await operation("execution.get", {
                        execution_id: execution.id,
                      }),
                    );
                  })
                }
              >
                Run admitted model evaluations · ≤128 output tokens per call
              </Button>
              <Button
                disabled={
                  !["prepared", "queued", "running"].includes(
                    execution.status,
                  ) || !allowed("execution.cancel")
                }
                onClick={() =>
                  act(async () => {
                    await mutation("execution.cancel", {
                      execution_id: execution.id,
                    });
                    setExecution(
                      await operation("execution.get", {
                        execution_id: execution.id,
                      }),
                    );
                  })
                }
              >
                Cancel
              </Button>
              {execution.error && (
                <Alert type="error" title={execution.error.message} />
              )}
            </Space>
          )}
        </Space>
      </Card>
      <Card title="Source-bound ancillary scores">
        <Table
          size="small"
          scroll={{ x: 650 }}
          rowKey="id"
          dataSource={scores}
          columns={[
            {
              title: "Source run",
              render: (_, s: Score) => s.content.source.run_id,
            },
            {
              title: "Dimension",
              render: (_, s: Score) => s.content.dimension,
            },
            { title: "Input", render: (_, s: Score) => s.content.input_scope },
            {
              title: "Score",
              render: (_, s: Score) =>
                s.content.score.state === "present"
                  ? JSON.stringify(s.content.score.value)
                  : (s.content.score.error ?? s.content.score.state),
            },
          ]}
        />
      </Card>
      <Card title="Offline score comparison and calibration">
        <Space orientation="vertical" style={{ width: "100%" }}>
          <Select
            mode="multiple"
            aria-label="Baseline evaluator scores"
            placeholder="First score cohort"
            value={left}
            options={scoreOptions}
            onChange={setLeft}
            style={{ width: "100%" }}
          />
          <Select
            mode="multiple"
            aria-label="Candidate evaluator scores"
            placeholder="Second score cohort"
            value={right}
            options={scoreOptions}
            onChange={setRight}
            style={{ width: "100%" }}
          />
          <Button
            disabled={!left.length || !right.length}
            onClick={() =>
              act(async () =>
                setAnalysis(await operation("scores.compare", { left, right })),
              )
            }
          >
            Compare saved scores without inference
          </Button>
          {allowed("calibration.save") && (
            <label>
              Import protected CalibrationManifest{" "}
              <input
                type="file"
                accept=".json"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f)
                    act(async () => {
                      if (f.size > 1024 * 1024)
                        throw new Error("Manifest exceeds 1 MiB.");
                      const saved = await mutation<Revision>(
                        "calibration.save",
                        { manifest: JSON.parse(await f.text()) },
                      );
                      setCalibration(saved.id);
                    });
                }}
              />
            </label>
          )}
          <Input
            aria-label="Calibration manifest identity"
            placeholder="Frozen calibration manifest digest"
            value={calibration}
            onChange={(e) => setCalibration(e.target.value)}
          />
          <Button
            disabled={!allowed("calibration.report") || !calibration}
            onClick={() =>
              act(async () =>
                setAnalysis(
                  await operation("calibration.report", {
                    calibration_id: calibration,
                    score_ids: left,
                  }),
                ),
              )
            }
          >
            Reopen fixed calibration report
          </Button>
          {analysis && (
            <>
              <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
                {JSON.stringify(analysis, null, 2)}
              </pre>
              <Button
                onClick={() =>
                  downloadJson("saved-score-analysis.json", analysis)
                }
              >
                Export analysis
              </Button>
            </>
          )}
          <Typography.Text type="secondary">
            Model and deterministic evaluations attach ancillary scores.
            Official benchmark scores keep their existing scorer.
          </Typography.Text>
        </Space>
      </Card>
      <Card title="Saved rules">
        <List
          dataSource={rules}
          renderItem={(r) => (
            <List.Item
              actions={[
                <Button
                  key="select"
                  onClick={() => {
                    setRuleId(r.id);
                    setSelectedDefinition(r.content.evaluator.id);
                    setSelectedRuns(r.content.run_ids);
                    setRate(r.content.sampling.rate);
                    setSeed(r.content.sampling.seed);
                    setLimit(r.content.limit);
                    setMaxCalls(r.content.max_calls);
                  }}
                >
                  Select
                </Button>,
              ]}
            >
              {r.content.name} · v{r.version}
            </List.Item>
          )}
        />
      </Card>
    </Space>
  );
}
