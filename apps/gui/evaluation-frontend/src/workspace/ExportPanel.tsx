import { useEffect, useState } from "react";
import { Alert, Button, Card, Input, Progress, Space, Typography } from "antd";
import { downloadJson, mutation, operation } from "./client";
import type { Revision } from "./client";
import ObjectExportPanel from "./ObjectExportPanel";

type Export = Revision<{
  status: string;
  count: number;
  total: number;
  completeness: string;
  pages: { index: number; sha256: string; count: number }[];
  error?: { type: string; message: string } | null;
}>;

export default function ExportPanel({ runs }: { runs: string[] }) {
  const [identity, setIdentity] = useState("");
  const [current, setCurrent] = useState<Export | null>(null);
  const [error, setError] = useState("");
  const exportId = current?.id;
  const active =
    current?.content.status === "running" ||
    current?.content.status === "queued";
  useEffect(() => {
    if (!exportId || !active) return;
    const controller = new AbortController();
    const interval = setInterval(() => {
      operation<Export>(
        "export.get",
        { export_id: exportId },
        controller.signal,
      )
        .then(setCurrent)
        .catch((e) => {
          if (!controller.signal.aborted) setError(String(e));
        });
    }, 750);
    return () => {
      clearInterval(interval);
      controller.abort();
    };
  }, [exportId, active]);
  async function act(action: () => Promise<void>) {
    setError("");
    try {
      await action();
    } catch (e) {
      setError(String(e));
    }
  }
  return (
    <Card title="Durable public export">
      <Space orientation="vertical" style={{ width: "100%" }}>
        {error && <Alert type="error" title={error} />}
        <Typography.Text>
          Materialize a fixed public source snapshot. Progress and pages survive
          refresh. Changed sources require a new export.
        </Typography.Text>
        <Space wrap>
          <Button
            disabled={!runs.length || active}
            onClick={() =>
              act(async () => {
                const value = await mutation<Export>("export.prepare", {
                  run_ids: runs,
                  page_size: 100,
                });
                setCurrent(value);
                setIdentity(value.id);
              })
            }
          >
            Prepare durable export
          </Button>
          <Input
            aria-label="Export ID"
            value={identity}
            onChange={(e) => setIdentity(e.target.value)}
            placeholder="Retained export ID"
          />
          <Button
            disabled={!identity}
            onClick={() =>
              act(async () => {
                setCurrent(
                  await operation<Export>("export.recover", {
                    export_id: identity,
                  }),
                );
              })
            }
          >
            Reopen export
          </Button>
        </Space>
        {current && (
          <>
            <Typography.Text copyable>{current.id}</Typography.Text>
            <Typography.Text>
              {current.content.status} ·{" "}
              {current.content.completeness.replaceAll("_", " ")}
            </Typography.Text>
            <Progress
              percent={
                current.content.total
                  ? Math.round(
                      (100 * current.content.count) / current.content.total,
                    )
                  : 0
              }
            />
            <Typography.Text>
              {current.content.count} / {current.content.total} observations ·{" "}
              {current.content.pages.length} retained pages
            </Typography.Text>
            {current.content.error && (
              <Alert
                type="error"
                title={current.content.error.type}
                description={current.content.error.message}
              />
            )}
            <Space wrap>
              <Button
                disabled={active || current.content.status === "completed"}
                onClick={() =>
                  act(async () => {
                    await mutation("export.start", {
                      export_id: current.id,
                      expected_version: current.version,
                    });
                    setCurrent(
                      await operation<Export>("export.get", {
                        export_id: current.id,
                      }),
                    );
                  })
                }
              >
                Start or resume export
              </Button>
              <Button
                disabled={current.content.status === "completed"}
                onClick={() =>
                  act(async () => {
                    setCurrent(
                      await mutation<Export>("export.cancel", {
                        export_id: current.id,
                        expected_version: current.version,
                      }),
                    );
                  })
                }
              >
                Cancel export
              </Button>
              <Button
                onClick={() =>
                  act(async () => {
                    const retained = await operation<Export>("export.get", {
                      export_id: current.id,
                    });
                    const pages = [];
                    for (const page of retained.content.pages) {
                      pages.push(
                        await operation("export.page", {
                          export_id: current.id,
                          index: page.index,
                        }),
                      );
                    }
                    downloadJson(`export-${current.id}.json`, {
                      manifest: retained,
                      pages,
                    });
                  })
                }
              >
                Download retained export
              </Button>
            </Space>
          </>
        )}
        <ObjectExportPanel
          runs={runs}
          exportId={
            current?.content.status === "completed" ? current.id : undefined
          }
        />
      </Space>
    </Card>
  );
}
