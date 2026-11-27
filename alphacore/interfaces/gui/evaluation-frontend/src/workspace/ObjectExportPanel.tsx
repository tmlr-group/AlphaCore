import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Input,
  InputNumber,
  Progress,
  Select,
  Space,
  Switch,
  Table,
  Typography,
} from "antd";
import { mutation, operation } from "./client";
import type { Revision } from "./client";
import { useWorkspace } from "./useWorkspace";

type Publication = Revision<{
  export_id: string;
  destination: string;
  status: string;
  completeness: string;
  next_object: number;
  page_count: number;
}>;
type ScheduleContent = {
  run_ids: string[];
  page_size: number;
  interval_seconds: number;
  destination: string;
  enabled: boolean;
};
type Schedule = Revision<ScheduleContent>;
type Window = Revision<{
  window: number;
  export_id: string;
  publication_id: string | null;
  status: string;
  skipped_windows: number;
}>;

export default function ObjectExportPanel({
  runs,
  exportId,
}: {
  runs: string[];
  exportId?: string;
}) {
  const { allowed } = useWorkspace();
  const canManage = allowed("export.schedule_save");
  const [targets, setTargets] = useState<{ id: string; profile: string }[]>([]);
  const [destination, setDestination] = useState("");
  const [name, setName] = useState("");
  const [interval, setInterval] = useState(3600);
  const [schedules, setSchedules] = useState<Schedule[]>([]);
  const [windows, setWindows] = useState<Window[]>([]);
  const [publications, setPublications] = useState<Publication[]>([]);
  const [current, setCurrent] = useState<Publication | null>(null);
  const [poller, setPoller] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const refresh = useCallback(async () => {
    const [saved, progress, uploads, status] = await Promise.all([
      operation<Schedule[]>("export.schedules"),
      operation<Window[]>("export.schedule_status"),
      operation<Publication[]>("export.publications"),
      operation<{ autostart: boolean }>("export.scheduler_status"),
    ]);
    setSchedules(saved);
    setWindows(progress);
    setPublications(uploads);
    setCurrent((old) =>
      old ? (uploads.find((p) => p.id === old.id) ?? old) : null,
    );
    setPoller(status.autostart);
    if (canManage) setTargets(await operation("export.targets"));
  }, [canManage]);
  useEffect(() => {
    refresh().catch((e) => setError(String(e)));
  }, [refresh]);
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
  return (
    <Card title="Object storage and scheduled exports">
      <Space orientation="vertical" style={{ width: "100%" }}>
        {error && <Alert type="error" title={error} />}
        <Typography.Paragraph>
          Upload public export pages to an administrator-configured destination.
          Completion requires verified remote pages and a final manifest.
          Scheduled polling is {poller ? "enabled" : "disabled"}. An active
          window finishes before the current window starts; skipped windows
          remain recorded.
        </Typography.Paragraph>
        <Space wrap>
          <Select
            aria-label="Object export destination"
            value={destination || undefined}
            placeholder="Storage destination"
            style={{ minWidth: 180 }}
            disabled={!canManage || busy}
            options={targets.map((t) => ({
              value: t.id,
              label: `${t.id} (${t.profile})`,
            }))}
            onChange={setDestination}
          />
          <Button
            disabled={!exportId || !destination || !canManage || busy}
            onClick={() =>
              act(async () =>
                setCurrent(
                  await mutation<Publication>("export.publish_prepare", {
                    export_id: exportId,
                    destination,
                  }),
                ),
              )
            }
          >
            Prepare object publication
          </Button>
          <Button disabled={busy} onClick={() => act(refresh)}>
            Refresh object exports
          </Button>
        </Space>
        <Select
          aria-label="Retained object publication"
          value={current?.id}
          placeholder="Reopen an object publication"
          style={{ width: "100%" }}
          options={publications.map((p) => ({
            value: p.id,
            label: `${p.id} · ${p.content.destination} · ${p.content.status}`,
          }))}
          onChange={(id) =>
            act(async () =>
              setCurrent(
                await operation<Publication>("export.publish_get", {
                  publication_id: id,
                }),
              ),
            )
          }
        />
        {current && (
          <>
            <Typography.Text copyable>{current.id}</Typography.Text>
            <Typography.Text>
              {current.content.status} ·{" "}
              {current.content.completeness.replaceAll("_", " ")} ·{" "}
              {current.content.next_object} / {current.content.page_count + 1}{" "}
              objects including manifest
            </Typography.Text>
            <Progress
              percent={Math.round(
                (100 * current.content.next_object) /
                  (current.content.page_count + 1),
              )}
            />
            <Space wrap>
              <Button
                disabled={
                  !canManage || busy || current.content.status === "completed"
                }
                onClick={() =>
                  act(async () =>
                    setCurrent(
                      await mutation<Publication>("export.publish_step", {
                        publication_id: current.id,
                        expected_version: current.version,
                        resume: current.content.status === "cancelled",
                      }),
                    ),
                  )
                }
              >
                {current.content.status === "cancelled"
                  ? "Resume object publication"
                  : "Verify or upload next object"}
              </Button>
              <Button
                disabled={
                  !canManage ||
                  busy ||
                  ["completed", "cancelled"].includes(current.content.status)
                }
                onClick={() =>
                  act(async () =>
                    setCurrent(
                      await mutation<Publication>("export.publish_cancel", {
                        publication_id: current.id,
                        expected_version: current.version,
                      }),
                    ),
                  )
                }
              >
                Cancel object publication
              </Button>
            </Space>
          </>
        )}
        <Space wrap>
          <Input
            aria-label="Export schedule name"
            placeholder="New schedule name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            disabled={!canManage || busy}
          />
          <InputNumber
            aria-label="Export interval seconds"
            min={60}
            max={86400}
            value={interval}
            onChange={(v) => setInterval(v ?? 3600)}
            disabled={!canManage || busy}
          />
          <Button
            disabled={
              !canManage || busy || !runs.length || !destination || !name.trim()
            }
            onClick={() =>
              act(() =>
                mutation("export.schedule_save", {
                  schedule_id: name.trim(),
                  expected_version: 0,
                  content: {
                    run_ids: runs,
                    page_size: 100,
                    interval_seconds: interval,
                    destination,
                    enabled: true,
                  },
                }),
              )
            }
          >
            Save export schedule
          </Button>
          <Button
            disabled={
              !canManage || busy || !schedules.some((s) => s.content.enabled)
            }
            onClick={() => act(() => operation("export.schedule_tick"))}
          >
            Advance scheduled exports
          </Button>
        </Space>
        <Table
          size="small"
          rowKey="id"
          dataSource={schedules}
          columns={[
            { title: "Schedule", dataIndex: "id" },
            {
              title: "Destination and interval",
              render: (_, s) =>
                `${s.content.destination} · ${s.content.interval_seconds}s`,
            },
            {
              title: "Source runs",
              render: (_, s) => s.content.run_ids.join(", "),
            },
            {
              title: "Window",
              render: (_, s) => {
                const w = windows.find((w) => w.id === s.id)?.content;
                return w
                  ? `${w.status} · ${new Date(w.window * 1000).toISOString()} · ${w.skipped_windows} skipped`
                  : "No window yet";
              },
            },
            {
              title: "Enabled",
              render: (_, s) => (
                <Switch
                  aria-label={`Enable schedule ${s.id}`}
                  checked={s.content.enabled}
                  disabled={!canManage || busy}
                  onChange={(enabled) =>
                    act(() =>
                      mutation("export.schedule_save", {
                        schedule_id: s.id,
                        expected_version: s.version,
                        content: {
                          run_ids: s.content.run_ids,
                          page_size: s.content.page_size,
                          interval_seconds: s.content.interval_seconds,
                          destination: s.content.destination,
                          enabled,
                        },
                      }),
                    )
                  }
                />
              ),
            },
            {
              title: "Active window",
              render: (_, s) => (
                <Button
                  disabled={
                    !canManage ||
                    busy ||
                    !windows.some(
                      (w) =>
                        w.id === s.id &&
                        !["completed", "failed"].includes(w.content.status),
                    )
                  }
                  onClick={() =>
                    act(() =>
                      mutation("export.schedule_cancel", {
                        schedule_id: s.id,
                        expected_window: windows.find((w) => w.id === s.id)
                          ?.content.window,
                      }),
                    )
                  }
                >
                  Cancel window
                </Button>
              ),
            },
          ]}
        />
      </Space>
    </Card>
  );
}
