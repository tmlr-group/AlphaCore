import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  Alert,
  Button,
  Card,
  Input,
  InputNumber,
  List,
  Radio,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import { downloadJson, mutation, operation } from "./client";
import type { Revision } from "./client";
import { useWorkspace } from "./useWorkspace";
import RunPopulations from "./RunPopulations";
import type { RunPopulation } from "./RunPopulations";

type Frozen = {
  id: string;
  name: string;
  cases: { id: string; name: string; version: number }[];
};
type Choice = Revision<{ name: string; type?: string }>;
type Experiment = {
  id: string;
  name: string;
  runs: {
    name: string;
    run_id: string;
    state: string;
    job_id: string | null;
  }[];
  jobs?: {
    job_id: string;
    run_id: string;
    status: string;
    accuracy: number | null;
    error?: string;
  }[];
};
type Policy = {
  schema: string;
  name: string;
  minimum_coverage: number;
  maximum_regression: number;
  critical_cases: string[];
  require_approved_baseline: boolean;
};
type Approval = Revision<{ run_id: string }>;
type Decision = {
  state: string;
  decision_sha256?: string;
  comparison?: {
    mean_score_delta: number | null;
    coverage: number;
    variants?: RunPopulation[];
    per_case: {
      task_id: string;
      sample_index: number;
      delta: number;
      baseline_score: number;
      candidate_score: number;
      candidate_source: object & { run_id: string };
    }[];
  };
};
export default function StudioExperiments() {
  const [params, setParams] = useSearchParams();
  const { allowed, error: accessError } = useWorkspace();
  const [freezes, setFreezes] = useState<Frozen[]>([]);
  const [prompts, setPrompts] = useState<Choice[]>([]);
  const [skills, setSkills] = useState<Choice[]>([]);
  const [connections, setConnections] = useState<Choice[]>([]);
  const [savedTrials, setSavedTrials] = useState<Choice[]>([]);
  const selectedTrials = params.getAll("selection");
  const selectionQuery = JSON.stringify(selectedTrials);
  const [problemVariable, setProblemVariable] = useState("problem");
  const [experiments, setExperiments] = useState<Experiment[]>([]);
  const [savedRuns, setSavedRuns] = useState<{ run_id: string }[]>([]);
  const [activeSnapshot, setActive] = useState<Experiment | null>(null);
  const linkedExperiment = params.get("experiment");
  const active =
    linkedExperiment && activeSnapshot?.id !== linkedExperiment
      ? null
      : activeSnapshot;
  const [freeze, setFreeze] = useState("");
  const [promptA, setPromptA] = useState("");
  const [promptB, setPromptB] = useState("");
  const [provider, setProvider] = useState("");
  const [runtimeSkills, setRuntimeSkills] = useState<string[]>([]);
  const [variables, setVariables] = useState("{}");
  const [configA, setConfigA] = useState("{}");
  const [configB, setConfigB] = useState("{}");
  const [assignment, setAssignment] = useState("paired");
  const [seed, setSeed] = useState("fixed-seed");
  const [calls, setCalls] = useState(2);
  const [tokens, setTokens] = useState(128);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [policies, setPolicies] = useState<Revision<Policy>[]>([]);
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [policyId, setPolicyId] = useState("regression");
  const [critical, setCritical] = useState<string[]>([]);
  const [baseline, setBaseline] = useState("");
  const [candidate, setCandidate] = useState("");
  const [approval, setApproval] = useState("");
  const [decision, setDecision] = useState<Decision | null>(null);
  const [populationSnapshot, setPopulationSnapshot] = useState<{
    selection: string;
    rows: RunPopulation[];
  } | null>(null);
  const populationSelection = JSON.stringify([
    ...new Set([baseline, candidate].filter(Boolean)),
  ]);
  const [linkedDecision, setLinkedDecision] = useState<{
    id: string;
    decision: Decision;
  } | null>(null);
  const decisionId = params.get("decision");
  const visibleDecision = decisionId
    ? linkedDecision?.id === decisionId
      ? linkedDecision.decision
      : null
    : decision;
  useEffect(() => {
    if (!linkedExperiment) return;
    const controller = new AbortController();
    operation<Experiment>(
      "experiment.status",
      { experiment_id: linkedExperiment },
      controller.signal,
    )
      .then((result) => {
        if (!controller.signal.aborted) setActive(result);
      })
      .catch((error) => {
        if (!controller.signal.aborted) setError(String(error));
      });
    return () => controller.abort();
  }, [linkedExperiment]);
  useEffect(() => {
    if (!decisionId) return;
    const controller = new AbortController();
    operation<Revision<{ decision: Decision }>[]>(
      "gate.decisions",
      {},
      controller.signal,
    )
      .then((values) => {
        if (controller.signal.aborted) return;
        const selected = values.find((item) => item.id === decisionId);
        if (!selected)
          throw new Error("The linked gate decision is unavailable");
        setLinkedDecision({
          id: decisionId,
          decision: selected.content.decision,
        });
      })
      .catch((error) => {
        if (!controller.signal.aborted) setError(String(error));
      });
    return () => controller.abort();
  }, [decisionId]);
  function openExperiment(value: Experiment) {
    setActive(value);
    setParams((previous) => {
      const next = new URLSearchParams(previous);
      next.set("experiment", value.id);
      return next;
    });
  }
  const refresh = useCallback(async (signal?: AbortSignal) => {
    const [f, p, s, c, e, g, b, t, r] = await Promise.all([
      operation<Frozen[]>("list_freezes", {}, signal),
      operation<Choice[]>("assets.list", { kind: "prompt" }, signal),
      operation<Choice[]>("assets.list", { kind: "skill" }, signal),
      operation<Choice[]>("connections.list", {}, signal),
      operation<Experiment[]>("experiment.list", {}, signal),
      operation<Revision<Policy>[]>("gate.list", {}, signal),
      operation<Approval[]>("baseline.list", {}, signal),
      operation<Choice[]>("trial.selections", {}, signal),
      operation<{ run_id: string }[]>("runs.list", {}, signal),
    ]);
    setFreezes(f);
    setPrompts(p);
    setSkills(s);
    setConnections(c);
    setExperiments(e);
    setPolicies(g);
    setApprovals(b);
    setSavedTrials(t);
    setSavedRuns(r);
  }, []);
  useEffect(() => {
    const c = new AbortController();
    refresh(c.signal).catch((e) => {
      if (!c.signal.aborted) setError(String(e));
    });
    return () => c.abort();
  }, [refresh, selectionQuery]);
  const identity = active?.id;
  const pending =
    !!active &&
    (!active.jobs ||
      active.jobs.some((j) =>
        ["pending", "running", "cancelling"].includes(j.status),
      ));
  useEffect(() => {
    if (!identity) return;
    const c = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const result = await operation<Experiment>(
          "experiment.status",
          { experiment_id: identity },
          c.signal,
        );
        if (!c.signal.aborted) {
          setActive(result);
          if (
            result.jobs?.some((j) =>
              ["pending", "running", "cancelling"].includes(j.status),
            )
          )
            timer = setTimeout(poll, 750);
        }
      } catch (e) {
        if (!c.signal.aborted) setError(String(e));
      }
    }
    poll();
    return () => {
      c.abort();
      clearTimeout(timer);
    };
  }, [identity, pending]);
  async function act(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  const selector = (values: Choice[], id: string) => {
    const selected = values.find((v) => v.id === id);
    if (!selected) throw new Error("Choose a saved asset and connection.");
    return { id: selected.id, version: selected.version };
  };
  async function prepare() {
    const variants = selectedTrials.length
      ? selectedTrials.map((id, index) => {
          const selected = savedTrials.find((item) => item.id === id);
          if (!selected)
            throw new Error("Choose an available saved trial selection");
          return {
            name: `${index + 1} · ${selected.content.name}`,
            selection: { id, version: selected.version },
            variables: JSON.parse(variables),
          };
        })
      : [
          {
            name: "A",
            prompt: selector(prompts, promptA),
            config: JSON.parse(configA),
          },
          {
            name: "B",
            prompt: selector(prompts, promptB || promptA),
            config: JSON.parse(configB),
          },
        ].map((v) => ({
          ...v,
          variables: JSON.parse(variables),
          skills: runtimeSkills.map((id) => selector(skills, id)),
          connection: selector(connections, provider),
        }));
    const result = await mutation<Experiment>("experiment.prepare", {
      name: "Frozen A/B experiment",
      freeze_id: freeze,
      variants,
      problem_variable: problemVariable,
      limits: {
        max_calls: calls,
        max_output_tokens: tokens,
        deadline_seconds: 120,
      },
      assignment,
      seed: assignment === "seeded" ? seed : null,
    });
    openExperiment(result);
    setBaseline(result.runs[0]?.run_id ?? "");
    setCandidate(result.runs[1]?.run_id ?? "");
  }
  const options = (values: Choice[]) =>
    values.map((v) => ({
      value: v.id,
      label: `${v.content.name} · v${v.version}`,
    }));
  const runs = [
    ...new Set([
      ...experiments.flatMap((e) => e.runs.map((r) => r.run_id)),
      ...savedRuns.map((r) => r.run_id),
    ]),
  ]
    .sort()
    .map((run_id) => ({ value: run_id, label: run_id }));
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      {(error || accessError) && (
        <Alert type="error" title={error || accessError} />
      )}
      <Card title="Prepare a frozen native experiment">
        <Space orientation="vertical" style={{ width: "100%" }}>
          <Select
            aria-label="Experiment frozen cases"
            placeholder="Frozen reviewed cases"
            value={freeze || undefined}
            options={freezes.map((f) => ({
              value: f.id,
              label: `${f.name} · ${f.cases.length} cases`,
            }))}
            onChange={setFreeze}
            style={{ width: "100%" }}
          />
          <Select
            mode="multiple"
            aria-label="Saved trial selections"
            placeholder="Use saved completed trial variants"
            value={selectedTrials}
            options={options(savedTrials)}
            onChange={(values) =>
              setParams((previous) => {
                const next = new URLSearchParams(previous);
                next.delete("selection");
                for (const value of values) next.append("selection", value);
                return next;
              })
            }
            style={{ width: "100%" }}
          />
          {!!selectedTrials.length && (
            <Alert
              type="info"
              title="Saved trial variants retain their tested prompts, skills, connection and settings."
            />
          )}
          <Space wrap>
            <Select
              aria-label="Baseline prompt"
              disabled={!!selectedTrials.length}
              placeholder="Variant A prompt"
              value={promptA || undefined}
              options={options(prompts)}
              onChange={setPromptA}
              style={{ minWidth: 210 }}
            />
            <Select
              aria-label="Candidate prompt"
              disabled={!!selectedTrials.length}
              placeholder="Variant B prompt (defaults to A)"
              value={promptB || undefined}
              options={options(prompts)}
              onChange={setPromptB}
              style={{ minWidth: 240 }}
            />
            <Select
              aria-label="Experiment connection"
              disabled={!!selectedTrials.length}
              placeholder="Model connection"
              value={provider || undefined}
              options={options(connections)}
              onChange={setProvider}
              style={{ minWidth: 210 }}
            />
          </Space>
          <Select
            mode="multiple"
            aria-label="Experiment runtime skills"
            disabled={!!selectedTrials.length}
            value={runtimeSkills}
            placeholder="Frozen runtime skills"
            options={options(skills)}
            onChange={setRuntimeSkills}
            style={{ width: "100%" }}
          />
          <Typography.Text>
            Each frozen task supplies its input to the variable named below.
            Additional variables override the saved trial values.
          </Typography.Text>
          <Input
            aria-label="Case input variable"
            value={problemVariable}
            onChange={(e) => setProblemVariable(e.target.value)}
          />
          <Input.TextArea
            aria-label="Experiment variables"
            value={variables}
            onChange={(e) => setVariables(e.target.value)}
            rows={3}
          />
          <Space wrap>
            <label>
              Variant A settings (JSON)
              <Input.TextArea
                aria-label="Experiment baseline settings"
                disabled={!!selectedTrials.length}
                value={configA}
                onChange={(e) => setConfigA(e.target.value)}
                rows={3}
              />
            </label>
            <label>
              Variant B settings (JSON)
              <Input.TextArea
                aria-label="Experiment candidate settings"
                disabled={!!selectedTrials.length}
                value={configB}
                onChange={(e) => setConfigB(e.target.value)}
                rows={3}
              />
            </label>
          </Space>
          <Space wrap>
            <Radio.Group
              value={assignment}
              options={[
                { value: "paired", label: "Every case in both variants" },
                { value: "seeded", label: "Fixed seeded assignment" },
              ]}
              onChange={(e) => setAssignment(e.target.value)}
            />
            {assignment === "seeded" && (
              <Input
                aria-label="Assignment seed"
                value={seed}
                onChange={(e) => setSeed(e.target.value)}
              />
            )}
            <Typography.Text>Maximum calls</Typography.Text>
            <InputNumber
              aria-label="Experiment maximum calls"
              min={1}
              max={100}
              value={calls}
              onChange={(n) => setCalls(n ?? 2)}
            />
            <Typography.Text>Output tokens per call</Typography.Text>
            <InputNumber
              aria-label="Experiment maximum output tokens"
              min={1}
              max={4096}
              value={tokens}
              onChange={(n) => setTokens(n ?? 128)}
            />
            <Button
              type="primary"
              disabled={!allowed("experiment.prepare")}
              loading={busy}
              onClick={() => act(prepare)}
            >
              Prepare experiment
            </Button>
          </Space>
        </Space>
      </Card>
      {active && (
        <Card
          title={`${active.name} · retained native jobs`}
          extra={
            <Space wrap>
              <Button
                disabled={
                  !allowed("experiment.submit") ||
                  active.runs.every((r) => r.state === "submitted")
                }
                onClick={() =>
                  act(async () =>
                    setActive(
                      await mutation<Experiment>("experiment.submit", {
                        experiment_id: active.id,
                      }),
                    ),
                  )
                }
              >
                Submit admitted experiment
              </Button>
              <Button
                disabled={!allowed("experiment.cancel")}
                onClick={() =>
                  act(async () => {
                    await mutation("experiment.cancel", {
                      experiment_id: active.id,
                    });
                    setActive(
                      await operation<Experiment>("experiment.status", {
                        experiment_id: active.id,
                      }),
                    );
                  })
                }
              >
                Cancel jobs
              </Button>
              <Button
                onClick={() =>
                  downloadJson(`experiment-${active.id}.json`, active)
                }
              >
                Export experiment
              </Button>
            </Space>
          }
        >
          <Table
            size="small"
            scroll={{ x: 550 }}
            rowKey="run_id"
            pagination={false}
            dataSource={active.runs.map((r) => ({
              ...r,
              ...active.jobs?.find((j) => j.run_id === r.run_id),
            }))}
            columns={[
              { title: "Variant", dataIndex: "name" },
              {
                title: "State",
                render: (_, r) => <Tag>{r.status ?? r.state}</Tag>,
              },
              {
                title: "Official accuracy",
                dataIndex: "accuracy",
                render: (v) => (v == null ? "Unavailable" : String(v)),
              },
              {
                title: "Evidence",
                render: (_, r) => (
                  <Link
                    to={`/research?${new URLSearchParams({ run: r.run_id })}`}
                  >
                    Inspect source
                  </Link>
                ),
              },
            ]}
          />
        </Card>
      )}
      <Card title="Retained experiments">
        <List
          dataSource={experiments}
          renderItem={(e) => (
            <List.Item
              actions={[
                <Button
                  key="open"
                  onClick={() => {
                    openExperiment(e);
                    setBaseline(e.runs[0]?.run_id ?? "");
                    setCandidate(e.runs[1]?.run_id ?? "");
                  }}
                >
                  Reopen
                </Button>,
              ]}
            >
              {e.name}
            </List.Item>
          )}
        />
      </Card>
      <Card title="Versioned regression gate">
        <Space orientation="vertical" style={{ width: "100%" }}>
          <div
            style={{
              display: "grid",
              gridTemplateColumns:
                "repeat(auto-fit, minmax(min(240px, 100%), 1fr))",
              gap: 8,
              width: "100%",
              minWidth: 0,
            }}
          >
            <Select
              aria-label="Gate baseline run"
              disabled={busy}
              placeholder="Baseline run"
              value={baseline || undefined}
              options={runs}
              onChange={setBaseline}
              style={{ minWidth: 0, width: "100%" }}
            />
            <Select
              aria-label="Gate candidate run"
              disabled={busy}
              placeholder="Candidate run"
              value={candidate || undefined}
              options={runs}
              onChange={setCandidate}
              style={{ minWidth: 0, width: "100%" }}
            />
          </div>
          <Button
            disabled={
              busy ||
              !allowed("experiment.population") ||
              populationSelection === "[]"
            }
            onClick={() =>
              act(async () => {
                const result = await operation<{ runs: RunPopulation[] }>(
                  "experiment.population",
                  { run_ids: JSON.parse(populationSelection) },
                );
                setPopulationSnapshot({
                  selection: populationSelection,
                  rows: result.runs,
                });
              })
            }
          >
            Inspect saved run populations
          </Button>
          {populationSnapshot?.selection === populationSelection && (
            <RunPopulations rows={populationSnapshot.rows} />
          )}
          <Input
            aria-label="Gate policy ID"
            value={policyId}
            onChange={(e) => setPolicyId(e.target.value)}
          />
          <Select
            mode="multiple"
            aria-label="Critical gate cases"
            placeholder="Critical cases"
            value={critical}
            options={(freezes.find((f) => f.id === freeze)?.cases ?? []).map(
              (c) => ({ value: c.id, label: c.name }),
            )}
            onChange={setCritical}
            style={{ width: "100%" }}
          />
          <Space wrap>
            <Button
              disabled={busy || !allowed("gate.save")}
              onClick={() =>
                act(async () => {
                  const previous = policies.find((p) => p.id === policyId);
                  await mutation("gate.save", {
                    policy_id: policyId,
                    expected_version: previous?.version ?? 0,
                    content: {
                      schema: "diana.gate-policy.v1",
                      name: policyId,
                      minimum_coverage: 1,
                      maximum_regression: 0,
                      critical_cases: critical,
                      require_approved_baseline: true,
                    },
                  });
                })
              }
            >
              Save full-coverage gate policy
            </Button>
            <Button
              disabled={busy || !allowed("baseline.approve") || !baseline}
              onClick={() =>
                act(async () => {
                  const previous = approvals.find((b) => b.id === policyId);
                  const result = await mutation<Approval>("baseline.approve", {
                    baseline_id: policyId,
                    expected_version: previous?.version ?? 0,
                    run_id: baseline,
                  });
                  setApproval(result.id);
                })
              }
            >
              Explicitly approve selected baseline
            </Button>
            <Select
              aria-label="Approved baseline identity"
              placeholder="Approved baseline identity"
              value={approval || undefined}
              options={approvals.map((b) => ({
                value: b.id,
                label: `${b.id} · v${b.version}`,
              }))}
              onChange={setApproval}
              style={{ minWidth: 220 }}
            />
            <Button
              disabled={
                busy || !allowed("gate.evaluate") || !baseline || !candidate
              }
              onClick={() =>
                act(async () => {
                  const policy = policies.find((p) => p.id === policyId);
                  if (!policy)
                    throw new Error("Save or select an existing gate policy.");
                  const selected = approvals.find((b) => b.id === approval);
                  setDecision(
                    await operation<Decision>("gate.evaluate", {
                      policy: { id: policy.id, version: policy.version },
                      baseline,
                      candidate,
                      approved_baseline: selected
                        ? { id: selected.id, version: selected.version }
                        : null,
                    }),
                  );
                  setParams((previous) => {
                    const next = new URLSearchParams(previous);
                    next.delete("decision");
                    return next;
                  });
                })
              }
            >
              Evaluate saved evidence
            </Button>
            <Button
              disabled={
                busy || !allowed("gate.record") || !baseline || !candidate
              }
              onClick={() =>
                act(async () => {
                  const policy = policies.find((item) => item.id === policyId);
                  if (!policy) throw new Error("Choose a saved gate policy");
                  const selected = approvals.find(
                    (item) => item.id === approval,
                  );
                  const recorded = await mutation<
                    Revision<{ decision: Decision }>
                  >("gate.record", {
                    policy: { id: policy.id, version: policy.version },
                    baseline,
                    candidate,
                    approved_baseline: selected
                      ? { id: selected.id, version: selected.version }
                      : null,
                  });
                  setLinkedDecision({
                    id: recorded.id,
                    decision: recorded.content.decision,
                  });
                  setParams((previous) => {
                    const next = new URLSearchParams(previous);
                    next.set("decision", recorded.id);
                    return next;
                  });
                })
              }
            >
              Save gate decision for monitoring
            </Button>
          </Space>
          {visibleDecision && (
            <>
              <Alert
                type={visibleDecision.state === "pass" ? "success" : "warning"}
                title={visibleDecision.state.replaceAll("_", " ")}
                description={
                  visibleDecision.comparison
                    ? `Paired coverage ${visibleDecision.comparison.coverage}; mean score delta ${visibleDecision.comparison.mean_score_delta ?? "unavailable"}`
                    : undefined
                }
              />
              <Button
                onClick={() =>
                  downloadJson("gate-decision.json", visibleDecision)
                }
              >
                Export machine decision
              </Button>
              {visibleDecision.comparison?.variants && (
                <RunPopulations rows={visibleDecision.comparison.variants} />
              )}
              <Table
                size="small"
                scroll={{ x: 600 }}
                rowKey={(r) => JSON.stringify([r.task_id, r.sample_index ?? 0])}
                dataSource={visibleDecision.comparison?.per_case ?? []}
                columns={[
                  { title: "Case", dataIndex: "task_id" },
                  { title: "Sample", dataIndex: "sample_index" },
                  { title: "Baseline", dataIndex: "baseline_score" },
                  { title: "Candidate", dataIndex: "candidate_score" },
                  { title: "Delta", dataIndex: "delta" },
                  {
                    title: "Source",
                    render: (_, r) => (
                      <Link
                        to={`/research?${new URLSearchParams({ run: r.candidate_source.run_id, source: JSON.stringify(r.candidate_source) })}`}
                      >
                        Inspect
                      </Link>
                    ),
                  },
                ]}
              />
            </>
          )}
        </Space>
      </Card>
    </Space>
  );
}
