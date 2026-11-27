import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Input,
  Select,
  Space,
  Switch,
  Table,
  Tag,
} from "antd";
import { mutation, operation } from "../workspace/client";
import type { Revision } from "../workspace/client";
import type { Source } from "./model";

type Status = {
  version: number;
  state: string;
  indexed_rows: number;
  lag_bytes: number;
  pending_tail_bytes: number;
};
type Row = {
  source: Source;
  task_id: string;
  sample_index: number;
  search_truncated: boolean;
  official_score: { score: number | null; score_status: string | null };
};
type Page = { items: Row[]; cursor: string | null; total: number };
type Query = {
  search: string;
  filters: { field: string; op: string; value: unknown }[];
  sort: string;
  descending: boolean;
};
type View = Revision<{ name: string; run_id: string; query: Query }>;

export default function ObservationIndex({
  run,
  canIndex,
  onInspect,
  onSelect,
}: {
  run: string;
  canIndex: boolean;
  onInspect: (source: Source) => void;
  onSelect: (sources: Source[]) => void;
}) {
  const [status, setStatus] = useState<Status | null>(null);
  const [page, setPage] = useState<Page | null>(null);
  const [search, setSearch] = useState("");
  const [field, setField] = useState("score_status");
  const [value, setValue] = useState("");
  const [query, setQuery] = useState<Query>({
    search: "",
    filters: [],
    sort: "line",
    descending: false,
  });
  const [views, setViews] = useState<View[]>([]);
  const [viewName, setViewName] = useState("");
  const [live, setLive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const control = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        let current = await operation<Status>(
          "index.status",
          { run_id: run },
          control.signal,
        );
        if (
          live &&
          canIndex &&
          ["not_indexed", "lagging", "source_changed"].includes(current.state)
        ) {
          await mutation("index.step", {
            run_id: run,
            expected_version: current.version,
          });
          current = await operation<Status>(
            "index.status",
            { run_id: run },
            control.signal,
          );
        }
        if (control.signal.aborted) return;
        setStatus(current);
        const [saved, indexed] = await Promise.all([
          operation<View[]>("index.views", {}, control.signal),
          current.version
            ? operation<Page>(
                "index.query",
                { run_id: run, ...query },
                control.signal,
              )
            : null,
        ]);
        if (control.signal.aborted) return;
        setViews(saved.filter((view) => view.content.run_id === run));
        setPage(indexed);
      } catch (e) {
        if (!control.signal.aborted) setError(String(e));
      } finally {
        if (live && !control.signal.aborted) timer = setTimeout(poll, 2000);
      }
    }
    poll();
    return () => {
      control.abort();
      clearTimeout(timer);
    };
  }, [run, live, canIndex, query, refresh]);

  async function act(fn: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function step(rebuild: boolean) {
    const current = await operation<Status>("index.status", { run_id: run });
    await mutation("index.step", {
      run_id: run,
      expected_version: current.version,
      rebuild,
    });
    setRefresh((value) => value + 1);
  }
  function applyQuery() {
    let typed: unknown = value;
    if (["score", "sample_index"].includes(field)) {
      typed = Number(value);
      if (!value.trim() || !Number.isFinite(typed))
        throw new Error("Enter a numeric filter value");
    } else if (field === "correct") {
      if (!["true", "false"].includes(value))
        throw new Error("Correctness requires true or false");
      typed = value === "true";
    }
    setQuery({
      ...query,
      search,
      filters: value ? [{ field, op: "eq", value: typed }] : [],
    });
  }
  return (
    <Card title="Live source index" size="small">
      <Space orientation="vertical" style={{ width: "100%" }}>
        {error && (
          <Alert
            title={error}
            type="error"
            closable
            onClose={() => setError("")}
          />
        )}
        <Space wrap>
          <Tag>{status?.state ?? "Checking index"}</Tag>
          <Tag
            style={{
              whiteSpace: "normal",
              overflowWrap: "anywhere",
              maxWidth: "100%",
            }}
          >
            {status?.indexed_rows ?? 0} indexed · {status?.lag_bytes ?? 0}{" "}
            committed bytes waiting · {status?.pending_tail_bytes ?? 0}{" "}
            unfinished bytes
          </Tag>
          <Button
            disabled={busy || live || !canIndex}
            onClick={() => act(() => step(false))}
          >
            Index next batch
          </Button>
          <Button
            disabled={busy || live || !canIndex}
            onClick={() => act(() => step(true))}
          >
            Rebuild from source
          </Button>
          <Switch
            aria-label="Poll live source index"
            checked={live}
            disabled={busy || !canIndex}
            onChange={setLive}
          />
          <span>Poll live source</span>
        </Space>
        <Space wrap>
          <Input
            aria-label="Indexed public text"
            placeholder="Search admitted public text"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
          <Select
            aria-label="Index filter field"
            value={field}
            onChange={setField}
            style={{ width: 150 }}
            options={[
              "score_status",
              "score",
              "correct",
              "task_id",
              "sample_index",
              "attempt_id",
              "agent",
            ].map((option) => ({ value: option }))}
          />
          <Input
            aria-label="Index filter value"
            placeholder="Exact value (optional)"
            value={value}
            onChange={(event) => setValue(event.target.value)}
          />
          <Button disabled={busy} onClick={() => act(async () => applyQuery())}>
            Apply index query
          </Button>
          <Select
            aria-label="Index sort"
            value={query.sort}
            onChange={(sort) => setQuery({ ...query, sort })}
            options={["line", "task_id", "score", "timestamp"].map(
              (option) => ({ value: option }),
            )}
            style={{ width: 120 }}
          />
          <Switch
            aria-label="Index descending order"
            checked={query.descending}
            onChange={(descending) => setQuery({ ...query, descending })}
          />
        </Space>
        <Space wrap>
          <Input
            aria-label="Index view name"
            placeholder="Saved view name"
            value={viewName}
            onChange={(event) => setViewName(event.target.value)}
          />
          <Button
            disabled={busy || !canIndex || !viewName.trim()}
            onClick={() =>
              act(async () => {
                await mutation("index.view_save", {
                  view_id: crypto.randomUUID(),
                  expected_version: 0,
                  name: viewName,
                  run_id: run,
                  query,
                });
                setViews(
                  (await operation<View[]>("index.views")).filter(
                    (view) => view.content.run_id === run,
                  ),
                );
              })
            }
          >
            Save index view
          </Button>
          <Select
            aria-label="Saved index view"
            placeholder="Saved views"
            style={{ width: 200 }}
            value={undefined}
            options={views.map((view) => ({
              value: view.id,
              label: view.content.name,
            }))}
            onChange={(id) => {
              const saved = views.find((view) => view.id === id);
              if (saved) {
                setQuery(saved.content.query);
                setSearch(saved.content.query.search);
                setField(
                  saved.content.query.filters[0]?.field ?? "score_status",
                );
                setValue(String(saved.content.query.filters[0]?.value ?? ""));
              }
            }}
          />
        </Space>
        <Table<Row>
          size="small"
          rowKey={(row) => String(row.source.line)}
          dataSource={page?.items ?? []}
          pagination={false}
          scroll={{ x: 650 }}
          rowSelection={{
            onChange: (_, rows) => onSelect(rows.map((row) => row.source)),
          }}
          columns={[
            { title: "Task", dataIndex: "task_id" },
            { title: "Sample", dataIndex: "sample_index" },
            {
              title: "Score",
              render: (_, row) => row.official_score.score ?? "Unknown",
            },
            {
              title: "Score status",
              render: (_, row) => row.official_score.score_status ?? "Unknown",
            },
            {
              title: "Evidence",
              render: (_, row) => (
                <Space>
                  <Button onClick={() => onInspect(row.source)}>
                    Inspect indexed source
                  </Button>
                  {row.search_truncated && <Tag>Search prefix only</Tag>}
                </Space>
              ),
            },
          ]}
        />
        <Space wrap>
          <Tag>{page?.total ?? 0} matching indexed observations</Tag>
          <Button
            disabled={busy || !page?.cursor || live}
            onClick={() =>
              act(async () => {
                setPage(
                  await operation("index.query", {
                    run_id: run,
                    ...query,
                    cursor: page?.cursor,
                  }),
                );
              })
            }
          >
            Next index page
          </Button>
        </Space>
        <span>
          The index follows committed source rows. Task completion is separate.
          Full text admits up to 64 KiB per row; original evidence remains
          available for inspection.
        </span>
      </Space>
    </Card>
  );
}
