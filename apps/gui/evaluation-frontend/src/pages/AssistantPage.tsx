import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Input,
  InputNumber,
  List,
  Select,
  Space,
  Tag,
  Typography,
} from "antd";
import { listRuns } from "../api";
import { downloadJson, mutation, operation } from "../workspace/client";
import type { Revision } from "../workspace/client";
import { useWorkspace } from "../workspace/useWorkspace";
import type { Source } from "../research/model";

type QueryCitation = {
  kind: "query";
  operation: string;
  arguments: object;
  snapshot_sha256: string;
};
type Draft = { operation: string; arguments: Record<string, unknown> };
type Claim = {
  text: string;
  kind: "evidence" | "hypothesis";
  sources: (Source | QueryCitation)[];
};
type Execution = {
  id: string;
  name: string;
  status: string;
  event_cursor?: number;
  turn_index?: number;
  tool_operations?: string[];
  sources: Source[];
  query_evidence?: (QueryCitation & { result: unknown })[];
  results: {
    content: string;
    analysis?: { claims: Claim[]; drafts?: Draft[] };
    validation_error?: string;
    usage: object;
    seconds: number;
  }[];
  error?: { message: string };
};
type Observation = { source: Source; task_id: string; sample_index: number };
function initialSource(text: string | null): Source[] {
  try {
    const value = JSON.parse(text ?? "null");
    return value &&
      typeof value.run_id === "string" &&
      Number.isInteger(value.line) &&
      typeof value.sha256 === "string"
      ? [value]
      : [];
  } catch {
    return [];
  }
}
const key = (source: Source | QueryCitation) => JSON.stringify(source);
export default function AssistantPage() {
  const [params] = useSearchParams();
  const { allowed, capability, error: accessError } = useWorkspace();
  const [sources, setSources] = useState<Source[]>(() =>
    initialSource(params.get("source")),
  );
  const [run, setRun] = useState(
    () =>
      params.get("run") ?? initialSource(params.get("source"))[0]?.run_id ?? "",
  );
  const [runs, setRuns] = useState<string[]>([]);
  const [observations, setObservations] = useState<Observation[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [connections, setConnections] = useState<Revision<{ name: string }>[]>(
    [],
  );
  const [connection, setConnection] = useState("");
  const [question, setQuestion] = useState(
    "Explain the selected solver evidence. Distinguish facts from hypotheses.",
  );
  const [includeReports, setIncludeReports] = useState(false);
  const [queryText, setQueryText] = useState("[]");
  const [allowDrafts, setAllowDrafts] = useState(false);
  const [maxTokens, setMaxTokens] = useState(128);
  const [maxCalls, setMaxCalls] = useState(1);
  const [toolOperations, setToolOperations] = useState<string[]>([]);
  const [followup, setFollowup] = useState("");
  const [transcript, setTranscript] = useState<{
    id: string;
    messages: { role: string; content: unknown; tool_calls?: unknown }[];
  } | null>(null);
  const [queryPreview, setQueryPreview] = useState<unknown>(null);
  const [saved, setSaved] = useState<Execution[]>([]);
  const [active, setActive] = useState<Execution | null>(null);
  const [events, setEvents] = useState<Record<string, unknown>[]>([]);
  const [rubrics, setRubrics] = useState<{ id: string; name: string }[]>([]);
  const [rubric, setRubric] = useState("");
  const [action, setAction] = useState<Revision | null>(null);
  const currentAction =
    action?.content.execution_id === active?.id ? action : null;
  const [applied, setApplied] = useState<{
    action_id: string;
    result: unknown;
  } | null>(null);
  const [queue, setQueue] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(async (signal?: AbortSignal) => {
    const [c, e, r] = await Promise.all([
      operation<Revision<{ name: string }>[]>("connections.list", {}, signal),
      operation<Execution[]>("execution.list", { kind: "assistant" }, signal),
      operation<{ id: string; name: string }[]>("list_rubrics", {}, signal),
    ]);
    setConnections(c);
    setSaved(e);
    setRubrics(r);
  }, []);
  useEffect(() => {
    const c = new AbortController();
    refresh(c.signal).catch((e) => {
      if (!c.signal.aborted) setError(String(e));
    });
    listRuns()
      .then((rows) => setRuns(rows.map((r) => r.run_id)))
      .catch((e) => setError(String(e)));
    return () => c.abort();
  }, [refresh]);
  const activeId = active?.id;
  const activeStatus = active?.status;
  useEffect(() => {
    if (!activeId) return;
    const c = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let offset = 0;
    async function poll() {
      try {
        const [e, page] = await Promise.all([
          operation<Execution>(
            "execution.get",
            { execution_id: activeId },
            c.signal,
          ),
          operation<{ items: Record<string, unknown>[]; cursor: number }>(
            "execution.events",
            { execution_id: activeId, after: offset, limit: 1000 },
            c.signal,
          ),
        ]);
        if (c.signal.aborted) return;
        offset = page.cursor;
        setActive(e);
        setEvents((old) =>
          offset === page.items.length
            ? page.items
            : [...old, ...page.items].slice(-2000),
        );
        if (["queued", "running"].includes(e.status))
          timer = setTimeout(poll, 500);
      } catch (e) {
        if (!c.signal.aborted) setError(String(e));
      }
    }
    poll();
    return () => {
      c.abort();
      clearTimeout(timer);
    };
  }, [activeId, activeStatus]);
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
  function investigationQueries() {
    const custom = JSON.parse(queryText);
    if (!Array.isArray(custom))
      throw new Error("Saved evidence queries must be a list");
    return [
      ...(includeReports
        ? sources.map((source) => ({
            operation: "workflow.report",
            arguments: { source },
          }))
        : []),
      ...custom,
    ];
  }
  async function previewDraft(draft: Draft) {
    if (!active) throw new Error("Open a completed assistant response");
    setAction(null);
    setApplied(null);
    setQueue("");
    setAction(
      await mutation<Revision>("assistant.action_preview", {
        execution_id: active.id,
        operation: draft.operation,
        arguments: draft.arguments,
      }),
    );
  }
  async function load(more = false) {
    const page = await operation<{
      items: Observation[];
      cursor: string | null;
    }>("observe", {
      run_id: run,
      limit: 50,
      ...(more && cursor ? { cursor } : {}),
    });
    setObservations((old) => (more ? [...old, ...page.items] : page.items));
    setCursor(page.cursor);
  }
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Typography.Title level={2}>Evidence assistant</Typography.Title>
      {(error || accessError) && (
        <Alert type="error" title={error || accessError} />
      )}
      <Card title="Select checked workspace evidence">
        <Space orientation="vertical" style={{ width: "100%" }}>
          <Space wrap>
            <Select
              aria-label="Assistant source run"
              placeholder="Saved run"
              value={run || undefined}
              options={runs.map((value) => ({ value }))}
              onChange={(value) => {
                setRun(value);
                setObservations([]);
                setCursor(null);
              }}
              style={{ minWidth: 240, maxWidth: "100%" }}
            />
            <Button disabled={!run} onClick={() => act(() => load())}>
              Browse source samples
            </Button>
            <Tag>{sources.length} / 16 selected</Tag>
            <Button onClick={() => setSources([])}>Clear selection</Button>
          </Space>
          <List
            dataSource={observations}
            renderItem={(o) => (
              <List.Item>
                <Checkbox
                  checked={sources.some((s) => key(s) === key(o.source))}
                  disabled={
                    sources.length >= 16 &&
                    !sources.some((s) => key(s) === key(o.source))
                  }
                  onChange={(e) =>
                    setSources((old) =>
                      e.target.checked
                        ? [...old, o.source]
                        : old.filter((s) => key(s) !== key(o.source)),
                    )
                  }
                >
                  {o.task_id} · sample {o.sample_index}
                </Checkbox>
              </List.Item>
            )}
          />
          {cursor && (
            <Button onClick={() => act(() => load(true))}>
              Load more source samples
            </Button>
          )}
          <List
            size="small"
            dataSource={sources}
            renderItem={(source) => (
              <List.Item>
                <Link
                  to={`/research?${new URLSearchParams({ run: source.run_id, source: key(source) })}`}
                >
                  {source.run_id} · row {source.line}
                </Link>
              </List.Item>
            )}
          />
          <Input.TextArea
            aria-label="Evidence assistant question"
            rows={3}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
          />
          <Select
            aria-label="Assistant model connection"
            placeholder="Saved model connection"
            value={connection || undefined}
            options={connections.map((c) => ({
              value: c.id,
              label: c.content.name,
            }))}
            onChange={setConnection}
            style={{ width: "100%" }}
          />
          <Checkbox
            checked={includeReports}
            onChange={(event) => setIncludeReports(event.target.checked)}
          >
            Include delivered-context reports (up to 8 sources)
          </Checkbox>
          <details>
            <summary>Saved evidence queries</summary>
            <Input.TextArea
              aria-label="Investigation queries"
              value={queryText}
              onChange={(event) => setQueryText(event.target.value)}
              rows={5}
            />
          </details>
          <Button
            disabled={!allowed("assistant.evidence")}
            onClick={() =>
              act(async () =>
                setQueryPreview(
                  await operation("assistant.evidence", {
                    queries: investigationQueries(),
                  }),
                ),
              )
            }
          >
            Preview investigation evidence
          </Button>
          {queryPreview !== null && (
            <details>
              <summary>Checked query preview</summary>
              <pre
                style={{
                  whiteSpace: "pre-wrap",
                  overflowWrap: "anywhere",
                  maxHeight: 400,
                  overflow: "auto",
                }}
              >
                {JSON.stringify(queryPreview, null, 2)}
              </pre>
            </details>
          )}
          <Checkbox
            checked={allowDrafts}
            onChange={(event) => setAllowDrafts(event.target.checked)}
          >
            Request prompt, evaluator, dashboard or review draft proposals
          </Checkbox>
          <InputNumber
            aria-label="Assistant output token budget"
            min={1}
            max={4096}
            value={maxTokens}
            onChange={(value) => setMaxTokens(value ?? 128)}
          />
          <InputNumber
            aria-label="Assistant call budget"
            min={1}
            max={8}
            value={maxCalls}
            onChange={(value) => setMaxCalls(value ?? 1)}
          />
          <Select
            mode="multiple"
            aria-label="Admitted read-only assistant tools"
            placeholder="Optional read-only investigation tools"
            value={toolOperations}
            onChange={setToolOperations}
            style={{ width: "100%" }}
            options={(capability?.assistant_read_tools ?? []).map((value) => ({
              value,
            }))}
          />
          <Space wrap>
            <Tag>
              {maxCalls} calls maximum per turn · {maxTokens} output tokens per
              call · 120 seconds
            </Tag>
            <Button
              type="primary"
              loading={busy}
              disabled={!allowed("assistant.prepare") || !sources.length}
              onClick={() =>
                act(async () => {
                  const selected = connections.find((c) => c.id === connection);
                  if (!selected) throw new Error("Select a saved connection.");
                  setAction(null);
                  setQueue("");
                  setApplied(null);
                  setActive(
                    await mutation<Execution>("assistant.prepare", {
                      question,
                      sources,
                      queries: investigationQueries(),
                      allow_drafts: allowDrafts,
                      ...(toolOperations.length
                        ? { tool_operations: toolOperations }
                        : {}),
                      connection: {
                        id: selected.id,
                        version: selected.version,
                      },
                      limits: {
                        max_calls: maxCalls,
                        max_output_tokens: maxTokens,
                        deadline_seconds: 120,
                      },
                    }),
                  );
                })
              }
            >
              Prepare evidence response
            </Button>
          </Space>
        </Space>
      </Card>
      {active && (
        <Card
          title={`${active.name} · ${active.status}`}
          extra={
            <Space wrap>
              <Button
                disabled={
                  active.status !== "prepared" || !allowed("execution.start")
                }
                onClick={() =>
                  act(async () => {
                    await mutation("execution.start", {
                      execution_id: active.id,
                    });
                    setActive(
                      await operation("execution.get", {
                        execution_id: active.id,
                      }),
                    );
                  })
                }
              >
                Run admitted response
              </Button>
              <Button
                disabled={
                  !["prepared", "queued", "running"].includes(active.status) ||
                  !allowed("execution.cancel")
                }
                onClick={() =>
                  act(async () => {
                    await mutation("execution.cancel", {
                      execution_id: active.id,
                    });
                    setActive(
                      await operation("execution.get", {
                        execution_id: active.id,
                      }),
                    );
                  })
                }
              >
                Cancel
              </Button>
              <Button
                onClick={() =>
                  downloadJson(`assistant-${active.id}.json`, {
                    ...active,
                    events,
                  })
                }
              >
                Export retained response
              </Button>
            </Space>
          }
        >
          <Space orientation="vertical" style={{ width: "100%" }}>
            <Input.TextArea
              aria-label="Assistant follow-up question"
              value={followup}
              onChange={(event) => setFollowup(event.target.value)}
              rows={2}
            />
            <Space wrap>
              <Button
                disabled={
                  busy ||
                  !followup.trim() ||
                  !active.event_cursor ||
                  !["completed", "invalid_output", "cancelled"].includes(
                    active.status,
                  ) ||
                  !allowed("assistant.continue")
                }
                onClick={() =>
                  act(async () => {
                    await mutation("assistant.continue", {
                      execution_id: active.id,
                      question: followup,
                      expected_cursor: active.event_cursor,
                      limits: {
                        max_calls: maxCalls,
                        max_output_tokens: maxTokens,
                        deadline_seconds: 120,
                      },
                    });
                    setActive(
                      await operation("execution.get", {
                        execution_id: active.id,
                      }),
                    );
                    setFollowup("");
                  })
                }
              >
                Prepare follow-up
              </Button>
              <Button
                disabled={busy || !allowed("assistant.conversation")}
                onClick={() =>
                  act(async () => {
                    setTranscript(
                      await operation("assistant.conversation", {
                        execution_id: active.id,
                      }),
                    );
                  })
                }
              >
                Open conversation transcript
              </Button>
              <Tag>Turn {(active.turn_index ?? 0) + 1}</Tag>
            </Space>
            {transcript?.id === active.id && (
              <details open>
                <summary>Retained conversation</summary>
                {transcript.messages.map((entry, index) => (
                  <div key={index}>
                    <Tag>{entry.role}</Tag>
                    <pre
                      style={{
                        whiteSpace: "pre-wrap",
                        overflowWrap: "anywhere",
                        maxHeight: 300,
                        overflow: "auto",
                      }}
                    >
                      {typeof entry.content === "string"
                        ? entry.content
                        : JSON.stringify(entry.content, null, 2)}
                      {entry.tool_calls
                        ? JSON.stringify(entry.tool_calls, null, 2)
                        : ""}
                    </pre>
                  </div>
                ))}
              </details>
            )}
            {active.error && (
              <Alert type="error" title={active.error.message} />
            )}{" "}
            {active.results.map((result, index) => (
              <Card size="small" key={index}>
                {result.validation_error ? (
                  <Alert
                    type="warning"
                    title="The response failed citation validation"
                    description={result.validation_error}
                  />
                ) : result.analysis ? (
                  <List
                    dataSource={result.analysis.claims}
                    renderItem={(claim) => (
                      <List.Item>
                        <Space orientation="vertical">
                          <Space>
                            <Tag
                              color={
                                claim.kind === "evidence" ? "blue" : "orange"
                              }
                            >
                              {claim.kind === "evidence"
                                ? "Observed evidence"
                                : "Hypothesis"}
                            </Tag>
                            <Typography.Text>{claim.text}</Typography.Text>
                          </Space>
                          <Space wrap>
                            {claim.sources.map((source) =>
                              "run_id" in source ? (
                                <Link
                                  key={key(source)}
                                  to={`/research?${new URLSearchParams({ run: source.run_id, source: key(source) })}`}
                                >
                                  Source row {source.line}
                                </Link>
                              ) : (
                                <details key={key(source)}>
                                  <summary>
                                    {source.operation} ·{" "}
                                    {source.snapshot_sha256.slice(0, 12)}
                                  </summary>
                                  <pre
                                    style={{
                                      whiteSpace: "pre-wrap",
                                      overflowWrap: "anywhere",
                                    }}
                                  >
                                    {JSON.stringify(
                                      active.query_evidence?.find(
                                        (item) =>
                                          item.snapshot_sha256 ===
                                          source.snapshot_sha256,
                                      ),
                                      null,
                                      2,
                                    )}
                                  </pre>
                                </details>
                              ),
                            )}
                          </Space>
                        </Space>
                      </List.Item>
                    )}
                  />
                ) : (
                  <Typography.Text>
                    Waiting for a validated retained response
                  </Typography.Text>
                )}
                <Typography.Text type="secondary">
                  {result.seconds.toFixed(2)} s · actual usage{" "}
                  {JSON.stringify(result.usage)}
                </Typography.Text>
                {result.analysis?.drafts?.map((draft, index) => (
                  <Card
                    key={index}
                    size="small"
                    title={`Proposed ${draft.operation}`}
                  >
                    <pre
                      style={{
                        whiteSpace: "pre-wrap",
                        overflowWrap: "anywhere",
                      }}
                    >
                      {JSON.stringify(draft.arguments, null, 2)}
                    </pre>
                    <Button
                      disabled={!allowed("assistant.action_preview") || busy}
                      onClick={() => act(() => previewDraft(draft))}
                    >
                      Preview proposed draft
                    </Button>
                  </Card>
                ))}
              </Card>
            ))}
            <details>
              <summary>Retained generation events ({events.length})</summary>
              <pre
                style={{
                  whiteSpace: "pre-wrap",
                  overflowWrap: "anywhere",
                  maxHeight: 300,
                  overflow: "auto",
                }}
              >
                {events.map((e) => JSON.stringify(e)).join("\n")}
              </pre>
            </details>
            {active.status === "completed" && (
              <Card
                size="small"
                title="Create a review draft from these sources"
              >
                <Space orientation="vertical" style={{ width: "100%" }}>
                  <Select
                    aria-label="Assistant review rubric"
                    placeholder="Review rubric"
                    value={rubric || undefined}
                    options={rubrics.map((r) => ({
                      value: r.id,
                      label: r.name,
                    }))}
                    onChange={setRubric}
                    style={{ width: "100%" }}
                  />
                  <Button
                    disabled={!allowed("assistant.action_preview") || !rubric}
                    onClick={() =>
                      act(async () =>
                        previewDraft({
                          operation: "create_queue",
                          arguments: {
                            name: "Assistant evidence review",
                            rubric_id: rubric,
                            sources: active.sources,
                          },
                        }),
                      )
                    }
                  >
                    Preview review-queue action
                  </Button>
                  {currentAction && (
                    <>
                      <Alert
                        type="info"
                        title="Validated native draft preview"
                        description={
                          <pre
                            style={{
                              whiteSpace: "pre-wrap",
                              overflowWrap: "anywhere",
                            }}
                          >
                            {JSON.stringify(
                              currentAction.content.validated_preview,
                              null,
                              2,
                            )}
                          </pre>
                        }
                      />
                      <Button
                        disabled={!allowed("assistant.action_approve") || busy}
                        onClick={() =>
                          act(async () => {
                            const result = await operation<{ id: string }>(
                              "assistant.action_approve",
                              { action_id: currentAction.id, approved: true },
                            );
                            if (
                              currentAction.content.operation === "create_queue"
                            )
                              setQueue(result.id);
                            setApplied({ action_id: currentAction.id, result });
                          })
                        }
                      >
                        Approve this draft action
                      </Button>
                    </>
                  )}
                  {applied && applied.action_id === currentAction?.id && (
                    <Alert
                      type="success"
                      title="Native draft applied"
                      description={
                        <pre
                          style={{
                            whiteSpace: "pre-wrap",
                            overflowWrap: "anywhere",
                          }}
                        >
                          {JSON.stringify(applied.result, null, 2)}
                        </pre>
                      }
                    />
                  )}
                  {queue && (
                    <Link
                      to={`/research?${new URLSearchParams({ queue, position: "0" })}`}
                    >
                      Open the canonical review queue
                    </Link>
                  )}
                </Space>
              </Card>
            )}
          </Space>
        </Card>
      )}
      <Card title="Retained conversations">
        <List
          dataSource={saved}
          renderItem={(e) => (
            <List.Item
              actions={[
                <Button
                  key="open"
                  onClick={() => {
                    setActive(e);
                    setEvents([]);
                    setAction(null);
                    setQueue("");
                  }}
                >
                  Reopen
                </Button>,
              ]}
            >
              {e.name} <Tag>{e.status}</Tag>
            </List.Item>
          )}
        />
      </Card>
    </Space>
  );
}
