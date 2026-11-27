import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  Alert,
  App,
  Button,
  Card,
  Col,
  Input,
  InputNumber,
  List,
  Modal,
  Row,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Typography,
} from "antd";
import { listRuns } from "../api";
import { research, requestBody, sourceParam } from "../research/api";
import { defaultRubric, emptyReview, textAnchor } from "../research/model";
import type {
  Case,
  Evidence,
  Frozen,
  Observation,
  Queue,
  QueueItem,
  Review,
  Rubric,
  Source,
  Value,
} from "../research/model";
import SequenceGraph from "../research/SequenceGraph";
import SourceFlow from "../research/SourceFlow";
import SourceIO from "../research/SourceIO";
import SourcePrices from "../research/SourcePrices";
import { operation } from "../workspace/client";
import ObservationIndex from "../research/ObservationIndex";
import ObservationStreams from "../research/ObservationStreams";
import Discussions from "../research/Discussions";
import { useWorkspace } from "../workspace/useWorkspace";

const { Title, Text, Paragraph } = Typography;

function JsonView({ value }: { value: unknown }) {
  return (
    <pre
      style={{
        whiteSpace: "pre-wrap",
        overflowWrap: "anywhere",
        maxHeight: 500,
        overflow: "auto",
        padding: 12,
        background: "#f8fafc",
        border: "1px solid #e2e8f0",
        borderRadius: 6,
      }}
    >
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

export default function ResearchPage() {
  const { capability, allowed } = useWorkspace();
  const authenticated = capability?.workspace.profile === "authenticated";
  const [params, setParams] = useSearchParams();
  const run = params.get("run") ?? "";
  const queueId = params.get("queue") ?? "";
  const position = Number(params.get("position") ?? 0);
  const selectedStep = Number(params.get("step") ?? 0);
  const [runs, setRuns] = useState<string[]>([]);
  const [observations, setObservations] = useState<Observation[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<Source[]>([]);
  const [evidence, setEvidence] = useState<Evidence | null>(null);
  const [queues, setQueues] = useState<Queue[]>([]);
  const [cases, setCases] = useState<Case[]>([]);
  const [freezes, setFreezes] = useState<Frozen[]>([]);
  const [item, setItem] = useState<QueueItem | null>(null);
  const [review, setReview] = useState<Review>(emptyReview(defaultRubric));
  const [rubricText, setRubricText] = useState(
    JSON.stringify(defaultRubric, null, 2),
  );
  const [rubricOpen, setRubricOpen] = useState(false);
  const [caseOpen, setCaseOpen] = useState(false);
  const [editingCase, setEditingCase] = useState<Case | null>(null);
  const [caseHistory, setCaseHistory] = useState<Case[] | null>(null);
  const [traceCase, setTraceCase] = useState<QueueItem | null>(null);
  const [scorerConfig, setScorerConfig] = useState("{}");
  const [manual, setManual] = useState({
    name: "",
    problem: "",
    ground_truth: "",
    scorer_name: "exact_match",
  });
  const [importOpen, setImportOpen] = useState(false);
  const [importText, setImportText] = useState("");
  const [importFormat, setImportFormat] = useState("json");
  const [freezeName, setFreezeName] = useState("Regression cases");
  const [caseSelection, setCaseSelection] = useState<Case[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const output = useRef<HTMLTextAreaElement>(null);
  const { message, modal } = App.useApp();

  const navigate = useCallback(
    (values: Record<string, string | null>) => {
      setParams((previous) => {
        const next = new URLSearchParams(previous);
        for (const [key, value] of Object.entries(values)) {
          if (value === null) next.delete(key);
          else next.set(key, value);
        }
        return next;
      });
    },
    [setParams],
  );

  const refresh = useCallback(async () => {
    const [q, c, f] = await Promise.all([
      research<Queue[]>("queues"),
      research<Case[]>("cases"),
      research<Frozen[]>("freezes"),
    ]);
    setQueues(q);
    setCases(c);
    setFreezes(f);
  }, []);

  useEffect(() => {
    let active = true;
    listRuns()
      .then((rows) => {
        if (active) setRuns(rows.map((row) => row.run_id));
      })
      .catch((e) => setError(String(e)));
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    refresh().catch((e) => setError(String(e)));
  }, [refresh]);

  const sourceText = params.get("source");
  const linkedCase = params.get("case");
  const linkedCaseVersion = params.get("case_version");
  useEffect(() => {
    if (!linkedCase) return;
    const controller = new AbortController();
    research<Case[]>(
      `cases/${encodeURIComponent(linkedCase)}/history`,
      undefined,
      controller.signal,
    )
      .then((history) => {
        if (controller.signal.aborted) return;
        const selected = linkedCaseVersion
          ? history.filter((item) => item.version === Number(linkedCaseVersion))
          : history;
        if (!selected.length)
          throw new Error("The linked case version is unavailable");
        setCaseHistory(selected);
      })
      .catch((error) => {
        if (!controller.signal.aborted) setError(String(error));
      });
    return () => controller.abort();
  }, [linkedCase, linkedCaseVersion]);
  useEffect(() => {
    const controller = new AbortController();
    if (sourceText && !queueId) {
      try {
        operation<Evidence>(
          "inspect.summary",
          { source: JSON.parse(sourceText) },
          controller.signal,
        )
          .then(setEvidence)
          .catch((e) => {
            if (!controller.signal.aborted) setError(String(e));
          });
      } catch {
        setError("The source link is invalid. Select an observation again.");
      }
    }
    return () => controller.abort();
  }, [sourceText, queueId]);

  useEffect(() => {
    if (!queueId) return;
    const controller = new AbortController();
    research<QueueItem>(
      `queues/${encodeURIComponent(queueId)}/items/${position}`,
      undefined,
      controller.signal,
    )
      .then((value) => {
        setItem(value);
        setEvidence(value.evidence);
        setReview(
          value.draft ?? value.accepted?.review ?? emptyReview(value.rubric),
        );
        setDirty(false);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(String(e));
      });
    return () => controller.abort();
  }, [queueId, position]);

  useEffect(() => {
    if (!dirty) return;
    const guard = (event: BeforeUnloadEvent) => {
      event.preventDefault();
    };
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, [dirty]);

  async function act(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function search(more = false) {
    const page = await research<{
      items: Observation[];
      cursor: string | null;
    }>(
      `observations?${new URLSearchParams({ run_id: run, search: query, ...(more && cursor ? { cursor } : {}) })}`,
    );
    setObservations((previous) =>
      more ? [...previous, ...page.items] : page.items,
    );
    setCursor(page.cursor);
    if (!more) setSelected([]);
  }

  async function createQueue() {
    const definition = JSON.parse(rubricText) as Rubric;
    const rubric = await research<Rubric>(
      "rubrics",
      await requestBody("rubrics", { definition }),
    );
    const queue = await research<Queue>(
      "queues",
      await requestBody("queues", {
        name: `${definition.name} · ${run}`,
        rubric_id: rubric.id,
        sources: selected,
      }),
    );
    await refresh();
    setRubricOpen(false);
    navigate({ queue: queue.id, position: "0", source: null, step: null });
  }

  async function save(complete: boolean) {
    if (!item || item.queue.id !== queueId || item.position !== position)
      throw new Error("Wait for the selected queue item to load");
    const result = await research<{
      revision: number;
      accepted_id: string | null;
    }>(
      "reviews",
      await requestBody("reviews", {
        queue_id: queueId,
        position,
        expected_revision: item.revision,
        review: authenticated
          ? { ...review, reviewer: capability.workspace.label }
          : review,
        complete,
      }),
    );
    const current = await research<QueueItem>(
      `queues/${queueId}/items/${position}`,
    );
    setItem(current);
    setDirty(false);
    await refresh();
    message.success(
      complete
        ? `Review accepted (${result.accepted_id?.slice(0, 8)})`
        : "Draft saved",
    );
  }

  function moveQueue(next: string, at: number) {
    const go = () => {
      setItem(null);
      setDirty(false);
      navigate({ queue: next, position: String(at), step: null });
    };
    if (dirty)
      modal.confirm({
        title: "Save this draft before navigating?",
        content: "Your current form has unsaved changes.",
        okText: "Save and continue",
        cancelText: "Stay here",
        onOk: async () => {
          await save(false);
          go();
        },
      });
    else go();
  }

  function setValue(name: string, value: Value) {
    setReview((previous) => ({
      ...previous,
      values: { ...previous.values, [name]: value },
    }));
    setDirty(true);
  }

  function download(frozen: Frozen) {
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(frozen, null, 2)], { type: "application/json" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = `diana-cases-${frozen.id.slice(0, 12)}.public.json`;
    link.click();
    URL.revokeObjectURL(url);
  }

  const current = queueId ? item?.evidence : evidence;
  const frozenRecipe = (f: Frozen) => ({
    benchmark: {
      name: "review_cases",
      config: { results_dir: "<your results directory>", freeze_id: f.id },
    },
    scorer: { name: f.cases[0]?.scorer_name },
  });

  return (
    <Space orientation="vertical" size="large" style={{ width: "100%" }}>
      <div>
        <Title level={2} style={{ marginBottom: 4 }}>
          Research workspace
        </Title>
        <Text type="secondary">
          Inspect saved evidence, accept reviews, and freeze regression cases.
        </Text>
      </div>
      {error && (
        <Alert
          title={error}
          type="error"
          showIcon
          closable
          onClose={() => setError("")}
        />
      )}
      <Tabs
        activeKey={params.get("workspace_tab") ?? "inspect"}
        onChange={(workspace_tab) => navigate({ workspace_tab })}
        items={[
          {
            key: "inspect",
            label: "Inspect & review",
            children: (
              <Row gutter={[16, 16]}>
                {run && allowed("mirror.streams") && (
                  <Col xs={24}>
                    <ObservationStreams
                      key={run}
                      run={run}
                      canManage={allowed("mirror.prepare")}
                    />
                  </Col>
                )}
                {run && allowed("index.status") && (
                  <Col xs={24}>
                    <ObservationIndex
                      key={run}
                      run={run}
                      canIndex={allowed("index.step")}
                      onSelect={setSelected}
                      onInspect={(source) =>
                        navigate({
                          source: sourceParam(source),
                          queue: null,
                          position: null,
                          step: null,
                        })
                      }
                    />
                  </Col>
                )}
                <Col xs={24} lg={8}>
                  <Card title="Source evidence">
                    <Space orientation="vertical" style={{ width: "100%" }}>
                      <Select
                        aria-label="Run"
                        placeholder="Select a run"
                        value={run || undefined}
                        options={runs.map((value) => ({ value }))}
                        style={{ width: "100%" }}
                        onChange={(value) => {
                          setObservations([]);
                          setCursor(null);
                          setSelected([]);
                          navigate({
                            run: value,
                            queue: null,
                            source: null,
                            position: null,
                          });
                        }}
                      />
                      <Input.Search
                        aria-label="Search evidence"
                        placeholder="Search task, input, output, tools"
                        value={query}
                        onChange={(event) => setQuery(event.target.value)}
                        onSearch={() => act(() => search())}
                        enterButton="Search"
                        disabled={!run || busy}
                      />
                      <List
                        dataSource={observations}
                        locale={{
                          emptyText:
                            "Select a run and search its saved evidence.",
                        }}
                        renderItem={(row) => (
                          <List.Item
                            actions={[
                              <Button
                                key="inspect"
                                size="small"
                                onClick={() =>
                                  navigate({
                                    source: sourceParam(row.source),
                                    queue: null,
                                    position: null,
                                    step: null,
                                  })
                                }
                              >
                                Inspect
                              </Button>,
                              <Button
                                key="select"
                                size="small"
                                type={
                                  selected.some(
                                    (s) =>
                                      s.line === row.source.line &&
                                      s.sha256 === row.source.sha256 &&
                                      s.run_id === row.source.run_id,
                                  )
                                    ? "primary"
                                    : "default"
                                }
                                onClick={() =>
                                  setSelected((previous) =>
                                    previous.some(
                                      (s) =>
                                        sourceParam(s) ===
                                        sourceParam(row.source),
                                    )
                                      ? previous.filter(
                                          (s) =>
                                            sourceParam(s) !==
                                            sourceParam(row.source),
                                        )
                                      : [...previous, row.source],
                                  )
                                }
                              >
                                Queue
                              </Button>,
                            ]}
                          >
                            <List.Item.Meta
                              title={row.task_id}
                              description={
                                <Space>
                                  <Tag>Sample {row.sample_index}</Tag>
                                  <Tag>
                                    {row.official_score.score_status ??
                                      "Unknown"}
                                  </Tag>
                                  <Text>
                                    Score:{" "}
                                    {row.official_score.score ?? "Unknown"}
                                  </Text>
                                </Space>
                              }
                            />
                          </List.Item>
                        )}
                      />
                      {cursor && (
                        <Button
                          loading={busy}
                          onClick={() => act(() => search(true))}
                        >
                          Load more
                        </Button>
                      )}
                      <Button
                        type="primary"
                        disabled={!selected.length || !allowed("create_queue")}
                        onClick={() => setRubricOpen(true)}
                      >
                        Create review queue ({selected.length})
                      </Button>
                      <Select
                        aria-label="Review queue"
                        placeholder="Open a review queue"
                        value={queueId || undefined}
                        style={{ width: "100%" }}
                        options={queues.map((q) => ({
                          value: q.id,
                          label: `${q.name} · ${q.completed}/${q.total}`,
                        }))}
                        onChange={(value) => moveQueue(value, 0)}
                      />
                      {queueId && (
                        <Space>
                          <Button
                            disabled={position <= 0 || busy}
                            onClick={() => moveQueue(queueId, position - 1)}
                          >
                            Back
                          </Button>
                          <Text>Item {position + 1}</Text>
                          <Button
                            disabled={
                              position + 1 >=
                                (queues.find((q) => q.id === queueId)?.total ??
                                  0) || busy
                            }
                            onClick={() => moveQueue(queueId, position + 1)}
                          >
                            Next
                          </Button>
                        </Space>
                      )}
                    </Space>
                  </Card>
                </Col>
                <Col xs={24} lg={16}>
                  <Space orientation="vertical" style={{ width: "100%" }}>
                    <Card
                      title={
                        current ? `Inspector · ${current.task_id}` : "Inspector"
                      }
                    >
                      {current ? (
                        <>
                          <Space
                            wrap
                            style={{ width: "100%" }}
                            styles={{ item: { minWidth: 0, maxWidth: "100%" } }}
                          >
                            <Tag>Source line {current.source.line}</Tag>
                            <Tag>Sample {current.sample_index}</Tag>
                            <Tag
                              style={{
                                whiteSpace: "normal",
                                overflowWrap: "anywhere",
                              }}
                            >
                              Attempt {current.attempt_id ?? "Unknown"}
                            </Tag>
                            <Tag>
                              Official score{" "}
                              {current.official_score.score ?? "Unknown"}
                            </Tag>
                            <Text copyable style={{ overflowWrap: "anywhere" }}>
                              {current.source.sha256}
                            </Text>
                          </Space>
                          <Space wrap style={{ marginTop: 12 }}>
                            <Link
                              to={`/studio?${new URLSearchParams({ tab: "assets", source: sourceParam(current.source) })}`}
                            >
                              Open generation in Studio
                            </Link>
                            <Link
                              to={`/assistant?${new URLSearchParams({ run: current.source.run_id, source: sourceParam(current.source) })}`}
                            >
                              Ask about this evidence
                            </Link>
                          </Space>
                          {current.payload_coverage?.startsWith("partial") && (
                            <Alert
                              type="info"
                              title="This preview is partial. Open Full IO and media to read or download the complete public payload."
                            />
                          )}
                          <Tabs
                            activeKey={params.get("tab") ?? "task"}
                            onChange={(tab) => navigate({ tab })}
                            items={[
                              {
                                key: "media",
                                label: "Full IO and media",
                                children: (
                                  <SourceIO
                                    key={JSON.stringify(current.source)}
                                    source={current.source}
                                    canEdit={allowed("media.upload")}
                                  />
                                ),
                              },
                              {
                                key: "prices",
                                label: "Prices and estimates",
                                children: (
                                  <SourcePrices
                                    key={current.source.run_id}
                                    run={current.source.run_id}
                                    canManage={allowed("pricing.save")}
                                    canEdit={allowed("pricing.freeze")}
                                  />
                                ),
                              },
                              {
                                key: "workflow",
                                label: "Workflow & information flow",
                                children: (
                                  <SourceFlow source={current.source} />
                                ),
                              },
                              {
                                key: "assets",
                                label: "Consumed prompts and skills",
                                children: current.asset_provenance ? (
                                  <JsonView value={current.asset_provenance} />
                                ) : (
                                  <Text type="secondary">
                                    This source did not retain prompt/skill
                                    provenance.
                                  </Text>
                                ),
                              },
                              {
                                key: "task",
                                label: "Task",
                                children: (
                                  <Paragraph
                                    style={{ whiteSpace: "pre-wrap" }}
                                    copyable
                                  >
                                    {current.problem}
                                  </Paragraph>
                                ),
                              },
                              {
                                key: "output",
                                label: "Output",
                                children: (
                                  <>
                                    <textarea
                                      aria-label="Source output"
                                      ref={output}
                                      readOnly
                                      value={current.raw_output ?? ""}
                                      style={{
                                        width: "100%",
                                        minHeight: 220,
                                        whiteSpace: "pre-wrap",
                                        fontFamily: "monospace",
                                      }}
                                    />
                                    <Button
                                      disabled={!item}
                                      onClick={() => {
                                        const el = output.current;
                                        if (el) {
                                          setReview((r) => ({
                                            ...r,
                                            anchor: textAnchor(
                                              current.raw_output ?? "",
                                              el.selectionStart,
                                              el.selectionEnd,
                                            ),
                                          }));
                                          setDirty(true);
                                        }
                                      }}
                                    >
                                      Anchor selected text in comment
                                    </Button>
                                  </>
                                ),
                              },
                              {
                                key: "request",
                                label: "Request",
                                children: (
                                  <JsonView value={current.request_messages} />
                                ),
                              },
                              {
                                key: "sequence",
                                label: "Sequence",
                                children: (
                                  <>
                                    <SequenceGraph
                                      steps={current.trajectory ?? []}
                                      selected={selectedStep}
                                      onSelect={(step) =>
                                        navigate({ step: String(step) })
                                      }
                                    />
                                    <JsonView
                                      value={current.trajectory?.[selectedStep]}
                                    />
                                  </>
                                ),
                              },
                            ]}
                          />
                        </>
                      ) : (
                        <Text type="secondary">
                          Select a source interaction to inspect its evidence.
                        </Text>
                      )}
                    </Card>
                    {current && (
                      <Discussions
                        key={sourceParam(current.source)}
                        source={current.source}
                        output={current.raw_output ?? ""}
                        queueId={queueId}
                      />
                    )}
                    {item && queueId && (
                      <Card
                        title={`Review · ${item.rubric.name} v${item.rubric.version}`}
                        extra={<Tag>{item.source_state}</Tag>}
                      >
                        <Space orientation="vertical" style={{ width: "100%" }}>
                          <Text type="secondary">
                            {authenticated
                              ? "Reviews use your authenticated workspace identity."
                              : "Reviewer labels describe this local review; they do not establish an authenticated identity."}
                          </Text>
                          <Input
                            aria-label="Reviewer"
                            placeholder="Local reviewer label"
                            value={
                              authenticated
                                ? capability.workspace.label
                                : review.reviewer
                            }
                            disabled={authenticated || !allowed("save_review")}
                            onChange={(e) => {
                              setReview((r) => ({
                                ...r,
                                reviewer: e.target.value,
                              }));
                              setDirty(true);
                            }}
                          />
                          {item.rubric.dimensions.map((d) => {
                            const v = review.values[d.name] ?? {
                              state: "missing",
                            };
                            return (
                              <div key={d.name}>
                                <Text strong>{d.name}</Text>
                                <Paragraph
                                  type="secondary"
                                  style={{ marginBottom: 4 }}
                                >
                                  {d.description}
                                </Paragraph>
                                <Space wrap>
                                  <Select
                                    aria-label={`${d.name} state`}
                                    value={v.state}
                                    style={{ width: 115 }}
                                    options={[
                                      "missing",
                                      "present",
                                      "error",
                                    ].map((value) => ({ value }))}
                                    onChange={(state) =>
                                      setValue(
                                        d.name,
                                        state === "present"
                                          ? {
                                              state,
                                              value:
                                                d.type === "numeric"
                                                  ? 0
                                                  : d.type === "boolean"
                                                    ? false
                                                    : d.type === "categorical"
                                                      ? (d.categories?.[0] ??
                                                        "")
                                                      : "",
                                            }
                                          : state === "error"
                                            ? { state, error: "" }
                                            : { state },
                                      )
                                    }
                                  />
                                  {v.state === "present" &&
                                    (d.type === "numeric" ? (
                                      <InputNumber
                                        aria-label={d.name}
                                        min={d.min}
                                        max={d.max}
                                        value={v.value as number}
                                        onChange={(value) =>
                                          setValue(
                                            d.name,
                                            value === null
                                              ? { state: "missing" }
                                              : { state: "present", value },
                                          )
                                        }
                                      />
                                    ) : d.type === "boolean" ? (
                                      <Select
                                        aria-label={d.name}
                                        value={String(v.value)}
                                        options={[
                                          { value: "true", label: "True" },
                                          { value: "false", label: "False" },
                                        ]}
                                        onChange={(value) =>
                                          setValue(d.name, {
                                            state: "present",
                                            value: value === "true",
                                          })
                                        }
                                      />
                                    ) : d.type === "categorical" ? (
                                      <Select
                                        aria-label={d.name}
                                        value={String(v.value)}
                                        options={d.categories?.map((value) => ({
                                          value,
                                        }))}
                                        onChange={(value) =>
                                          setValue(d.name, {
                                            state: "present",
                                            value,
                                          })
                                        }
                                      />
                                    ) : (
                                      <Input
                                        aria-label={d.name}
                                        value={String(v.value)}
                                        onChange={(e) =>
                                          setValue(d.name, {
                                            state: "present",
                                            value: e.target.value,
                                          })
                                        }
                                      />
                                    ))}
                                  {v.state === "error" && (
                                    <Input
                                      aria-label={`${d.name} error`}
                                      placeholder="Evaluator error"
                                      value={v.error}
                                      onChange={(e) =>
                                        setValue(d.name, {
                                          state: "error",
                                          error: e.target.value,
                                        })
                                      }
                                    />
                                  )}
                                </Space>
                              </div>
                            );
                          })}
                          <Input.TextArea
                            aria-label="Review comment"
                            placeholder="Comment"
                            value={review.comment}
                            onChange={(e) => {
                              setReview((r) => ({
                                ...r,
                                comment: e.target.value,
                              }));
                              setDirty(true);
                            }}
                          />
                          {review.anchor && (
                            <Alert
                              title={`Anchored: “${review.anchor.quote}”`}
                              type="info"
                              closable
                              onClose={() => {
                                setReview((r) => ({ ...r, anchor: null }));
                                setDirty(true);
                              }}
                            />
                          )}
                          <Input.TextArea
                            aria-label="Correction"
                            placeholder="Suggested output correction (optional)"
                            value={review.correction ?? ""}
                            onChange={(e) => {
                              setReview((r) => ({
                                ...r,
                                correction: e.target.value || null,
                              }));
                              setDirty(true);
                            }}
                          />
                          <Space wrap>
                            <Button
                              loading={busy}
                              disabled={
                                item.source_state !== "current" ||
                                !allowed("save_review")
                              }
                              onClick={() => act(() => save(false))}
                            >
                              Save draft
                            </Button>
                            <Button
                              type="primary"
                              loading={busy}
                              disabled={
                                (!authenticated && !review.reviewer.trim()) ||
                                !allowed("save_review") ||
                                item.source_state !== "current"
                              }
                              onClick={() => act(() => save(true))}
                            >
                              Accept review
                            </Button>
                            <Button
                              disabled={
                                !allowed("create_case") ||
                                !item.accepted ||
                                dirty ||
                                item.source_state !== "current"
                              }
                              onClick={() => {
                                setEditingCase(null);
                                setTraceCase(item);
                                setManual((m) => ({
                                  ...m,
                                  name: `${item.evidence.task_id} regression`,
                                }));
                                setScorerConfig("{}");
                                setCaseOpen(true);
                              }}
                            >
                              Create regression case
                            </Button>
                          </Space>
                        </Space>
                      </Card>
                    )}
                  </Space>
                </Col>
              </Row>
            ),
          },
          {
            key: "cases",
            label: `Cases & datasets (${cases.length})`,
            children: (
              <Space orientation="vertical" style={{ width: "100%" }}>
                <Space wrap>
                  <Button
                    disabled={!allowed("create_case")}
                    onClick={() => {
                      setEditingCase(null);
                      setTraceCase(null);
                      setScorerConfig("{}");
                      setCaseOpen(true);
                    }}
                  >
                    Create manual case
                  </Button>
                  <Button onClick={() => setImportOpen(true)}>
                    Import CSV / JSON
                  </Button>
                  <Input
                    aria-label="Dataset name"
                    value={freezeName}
                    onChange={(e) => setFreezeName(e.target.value)}
                  />
                  <Button
                    type="primary"
                    disabled={!caseSelection.length || !freezeName.trim()}
                    loading={busy}
                    onClick={() =>
                      act(async () => {
                        await research(
                          "freezes",
                          await requestBody("freezes", {
                            name: freezeName,
                            members: caseSelection.map((c) => ({
                              id: c.id,
                              version: c.version,
                            })),
                          }),
                        );
                        await refresh();
                        message.success("Dataset frozen");
                      })
                    }
                  >
                    Freeze selected ({caseSelection.length})
                  </Button>
                </Space>
                <Table
                  rowKey="id"
                  dataSource={cases}
                  pagination={{ pageSize: 20 }}
                  rowSelection={{
                    selectedRowKeys: caseSelection.map((c) => c.id),
                    onChange: (_, rows) => setCaseSelection(rows),
                    getCheckboxProps: (row) => ({ disabled: row.archived }),
                  }}
                  columns={[
                    { title: "Case", dataIndex: "name" },
                    { title: "Task", dataIndex: "problem", ellipsis: true },
                    { title: "Version", dataIndex: "version" },
                    { title: "Scorer", dataIndex: "scorer_name" },
                    {
                      title: "Review",
                      dataIndex: "review_id",
                      render: (value) => (value ? "Accepted" : "Manual"),
                    },
                    {
                      title: "Actions",
                      render: (_, row: Case) => (
                        <Space>
                          <Button
                            size="small"
                            onClick={() => {
                              setEditingCase(row);
                              setTraceCase(null);
                              setManual((m) => ({
                                ...m,
                                name: row.name,
                                problem: row.problem,
                              }));
                              setCaseOpen(true);
                            }}
                          >
                            Edit
                          </Button>
                          <Button
                            size="small"
                            onClick={() =>
                              act(async () => {
                                setCaseHistory(
                                  await research<Case[]>(
                                    `cases/${row.id}/history`,
                                  ),
                                );
                              })
                            }
                          >
                            History
                          </Button>
                          <Button
                            size="small"
                            onClick={() =>
                              act(async () => {
                                await research(
                                  "case-revisions",
                                  await requestBody("case-revisions", {
                                    case_id: row.id,
                                    expected_version: row.version,
                                    name: row.name,
                                    problem: row.problem,
                                    archived: !row.archived,
                                  }),
                                );
                                await refresh();
                                setCaseSelection([]);
                              })
                            }
                          >
                            {row.archived ? "Restore" : "Archive"}
                          </Button>
                        </Space>
                      ),
                    },
                  ]}
                />
                <List
                  header={<Title level={4}>Frozen datasets</Title>}
                  dataSource={freezes}
                  renderItem={(f) => (
                    <List.Item
                      actions={[
                        <Button key="export" onClick={() => download(f)}>
                          Export public inputs
                        </Button>,
                      ]}
                    >
                      <List.Item.Meta
                        title={`${f.name} · ${f.cases.length} cases`}
                        description={
                          <>
                            <Text copyable>{f.id}</Text>
                            <JsonView value={frozenRecipe(f)} />
                          </>
                        }
                      />
                    </List.Item>
                  )}
                />
              </Space>
            ),
          },
        ]}
      />
      <Modal
        title="Create a review queue"
        open={rubricOpen}
        onCancel={() => setRubricOpen(false)}
        onOk={() => act(createQueue)}
        confirmLoading={busy}
        width={720}
      >
        <Paragraph>
          Versioned rubric. Existing queues retain their exact definition.
        </Paragraph>
        <Input.TextArea
          aria-label="Rubric definition"
          rows={18}
          value={rubricText}
          onChange={(e) => setRubricText(e.target.value)}
        />
      </Modal>
      <Modal
        title={
          traceCase
            ? "Regression case from accepted review"
            : "Manual regression case"
        }
        open={caseOpen}
        onCancel={() => setCaseOpen(false)}
        confirmLoading={busy}
        onOk={() =>
          act(async () => {
            if (editingCase) {
              await research(
                "case-revisions",
                await requestBody("case-revisions", {
                  case_id: editingCase.id,
                  expected_version: editingCase.version,
                  name: manual.name,
                  problem: manual.problem,
                  archived: editingCase.archived,
                }),
              );
            } else
              await research(
                "cases",
                await requestBody("cases", {
                  name: manual.name,
                  ...(traceCase
                    ? {
                        source: traceCase.evidence.source,
                        review_id: traceCase.accepted?.id,
                        scorer_config: JSON.parse(scorerConfig),
                      }
                    : {
                        manual: {
                          problem: manual.problem,
                          ground_truth: manual.ground_truth,
                          scorer_name: manual.scorer_name,
                          scorer_config: JSON.parse(scorerConfig),
                          attachments: {},
                        },
                      }),
                }),
              );
            await refresh();
            setCaseOpen(false);
          })
        }
      >
        <Space orientation="vertical" style={{ width: "100%" }}>
          <Input
            aria-label="Case name"
            placeholder="Name"
            value={manual.name}
            onChange={(e) => setManual((m) => ({ ...m, name: e.target.value }))}
          />
          {!traceCase && (
            <>
              <Input.TextArea
                aria-label="Case task"
                placeholder="Public task"
                value={manual.problem}
                onChange={(e) =>
                  setManual((m) => ({ ...m, problem: e.target.value }))
                }
              />
              {!editingCase && (
                <>
                  <Input
                    aria-label="Private scoring reference"
                    placeholder="Private scoring reference"
                    value={manual.ground_truth}
                    onChange={(e) =>
                      setManual((m) => ({ ...m, ground_truth: e.target.value }))
                    }
                  />
                  <Input
                    aria-label="Scorer name"
                    value={manual.scorer_name}
                    onChange={(e) =>
                      setManual((m) => ({ ...m, scorer_name: e.target.value }))
                    }
                  />
                </>
              )}
            </>
          )}
          {!editingCase && (
            <>
              <Paragraph>Scorer settings for this regression case</Paragraph>
              <Input.TextArea
                aria-label="Scorer settings"
                value={scorerConfig}
                onChange={(e) => setScorerConfig(e.target.value)}
              />
            </>
          )}
        </Space>
      </Modal>
      <Modal
        title="Case history"
        open={caseHistory !== null}
        onCancel={() => {
          setCaseHistory(null);
          navigate({ case: null, case_version: null });
        }}
        footer={null}
      >
        <JsonView value={caseHistory} />
      </Modal>
      <Modal
        title="Import cases"
        open={importOpen}
        onCancel={() => setImportOpen(false)}
        confirmLoading={busy}
        width={720}
        onOk={() =>
          act(async () => {
            await research(
              "imports",
              await requestBody("imports", {
                content: importText,
                format: importFormat,
              }),
            );
            await refresh();
            setImportOpen(false);
          })
        }
      >
        <Space orientation="vertical" style={{ width: "100%" }}>
          <Select
            aria-label="Import format"
            value={importFormat}
            options={[
              { value: "json", label: "JSON" },
              { value: "csv", label: "CSV" },
            ]}
            onChange={setImportFormat}
          />
          <Paragraph>
            CSV: name,problem,ground_truth,scorer_name. JSON: array with the
            same fields and attachments as a name/base64 object.
          </Paragraph>
          <Input.TextArea
            aria-label="Import content"
            rows={14}
            value={importText}
            onChange={(e) => setImportText(e.target.value)}
          />
        </Space>
      </Modal>
    </Space>
  );
}
