import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Input,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import { operation } from "../workspace/client";
import type { Revision } from "../workspace/client";

type Stream = Revision<{
  source: { kind: "run" | "execution"; id: string };
  destination: string;
  enabled: boolean;
  status: string;
  observations: number;
  visible: number;
  queued_bytes: number;
  lag_bytes?: number;
  pending_tail_bytes?: number;
}>;
type Batch = {
  id: string;
  status: string;
  attempts: number;
  seen: string[];
  scan_complete: boolean;
  last_verified_at?: string;
};
type Destination = { id: string; project_id: string };

export default function RemoteIndex({
  run,
  canManage,
}: {
  run: string;
  canManage: boolean;
}) {
  const [streams, setStreams] = useState<Stream[]>([]);
  const [destinations, setDestinations] = useState<Destination[]>([]);
  const [destination, setDestination] = useState("");
  const [kind, setKind] = useState<"run" | "execution">("run");
  const [execution, setExecution] = useState("");
  const [selected, setSelected] = useState("");
  const [batches, setBatches] = useState<Batch[]>([]);
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const current = streams.find((row) => row.id === selected);
  const nextPending = batches.find((row) => row.status !== "visible")?.id;

  useEffect(() => {
    const control = new AbortController();
    Promise.all([
      operation<Stream[]>("mirror.streams", {}, control.signal),
      operation<Destination[]>("mirror.destinations", {}, control.signal),
      selected
        ? operation<Batch[]>(
            "mirror.batches",
            { stream_id: selected },
            control.signal,
          )
        : [],
    ])
      .then(([rows, targets, pages]) => {
        if (control.signal.aborted) return;
        setStreams(rows);
        setDestinations(targets);
        setBatches(pages);
      })
      .catch((e) => {
        if (!control.signal.aborted) setError(String(e));
      });
    return () => control.abort();
  }, [selected, refresh]);

  async function act(name: string, args: object) {
    setBusy(true);
    setError("");
    try {
      // A new click advances the durable owner, whose per-batch admission prevents
      // reposting uncertain work. Reusing an old success receipt would stall it.
      const result = await operation<Stream>(name, {
        ...args,
        request_id: crypto.randomUUID(),
      });
      const identity = name === "mirror.prepare" ? result.id : selected;
      const [rows, pages] = await Promise.all([
        operation<Stream[]>("mirror.streams"),
        identity
          ? operation<Batch[]>("mirror.batches", { stream_id: identity })
          : Promise.resolve([]),
      ]);
      setStreams(rows);
      setBatches(pages);
      if (name === "mirror.prepare") setSelected(result.id);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  const ready = canManage && !busy && !!current;
  return (
    <Card title="Remote indexing" size="small">
      <Space orientation="vertical" style={{ width: "100%" }}>
        {error && (
          <Alert
            type="error"
            title={error}
            closable
            onClose={() => setError("")}
          />
        )}
        {!destinations.length && (
          <Typography.Text type="secondary">
            Remote indexing is not configured for this workspace.
          </Typography.Text>
        )}
        {canManage && destinations.length > 0 && (
          <Space
            wrap
            style={{ width: "100%" }}
            styles={{ item: { minWidth: 0, maxWidth: "100%" } }}
          >
            <Select
              aria-label="Remote index source kind"
              style={{ width: "min(340px, 75vw)", maxWidth: "100%" }}
              value={kind}
              disabled={busy}
              onChange={setKind}
              options={[
                { value: "run", label: "Saved or live run" },
                {
                  value: "execution",
                  label: "Studio, evaluator or assistant execution",
                },
              ]}
            />
            {kind === "execution" ? (
              <Input
                aria-label="Remote index execution ID"
                value={execution}
                disabled={busy}
                onChange={(event) => setExecution(event.target.value)}
                placeholder="Native execution ID"
                style={{ width: "min(320px, 75vw)", maxWidth: "100%" }}
              />
            ) : (
              <Typography.Text style={{ overflowWrap: "anywhere" }}>
                {run}
              </Typography.Text>
            )}
            <Select
              aria-label="Remote index destination"
              value={destination || undefined}
              disabled={busy}
              placeholder="Admitted destination"
              onChange={setDestination}
              style={{ width: "min(240px, 75vw)", maxWidth: "100%" }}
              options={destinations.map((target) => ({
                value: target.id,
                label: target.id,
              }))}
            />
            <Button
              disabled={
                busy ||
                !destination ||
                (kind === "execution" && !execution.trim())
              }
              onClick={() =>
                act("mirror.prepare", {
                  source: { kind, id: kind === "run" ? run : execution.trim() },
                  destination,
                })
              }
            >
              Create index stream
            </Button>
          </Space>
        )}
        <Space
          wrap
          style={{ width: "100%" }}
          styles={{ item: { minWidth: 0, maxWidth: "100%" } }}
        >
          <Select
            aria-label="Remote index stream"
            value={selected || undefined}
            disabled={busy}
            onChange={setSelected}
            placeholder="Select an index stream"
            style={{ width: "min(420px, 78vw)", maxWidth: "100%" }}
            options={streams.map((row) => ({
              value: row.id,
              label: `${row.content.source.kind}: ${row.content.source.id}`,
            }))}
          />
          <Button
            disabled={busy}
            onClick={() => setRefresh((value) => value + 1)}
          >
            Refresh remote index
          </Button>
        </Space>
        {current && (
          <>
            <Space
              wrap
              style={{ width: "100%" }}
              styles={{ item: { minWidth: 0, maxWidth: "100%" } }}
            >
              <Tag style={{ whiteSpace: "normal", overflowWrap: "anywhere" }}>
                {current.content.status}
                {current.content.enabled ? " · enabled" : " · paused"}
              </Tag>
              <Tag>
                {current.content.visible} / {current.content.observations}{" "}
                source events verified
              </Tag>
              <Typography.Text>
                {current.content.queued_bytes} queued bytes ·{" "}
                {current.content.lag_bytes ?? "Unknown"} source bytes waiting at
                last collection
              </Typography.Text>
            </Space>
            <Typography.Paragraph type="secondary">
              Remote visibility is separate from job completion. These are
              source index events; their timestamps do not replace missing
              execution timing. A lost acknowledgement is reconciled before
              another publication. Pausing stops new publication; already
              admitted work retains its receipts.
            </Typography.Paragraph>
            <Space wrap>
              <Button
                disabled={
                  !ready ||
                  !current.content.enabled ||
                  current.content.status !== "active"
                }
                onClick={() =>
                  act("mirror.collect", {
                    stream_id: current.id,
                    expected_version: current.version,
                  })
                }
              >
                Collect source batch
              </Button>
              <Button
                disabled={!ready || current.content.status !== "active"}
                onClick={() => act("mirror.advance", { stream_id: current.id })}
              >
                Publish or reconcile
              </Button>
              <Button
                disabled={!ready || current.content.status !== "active"}
                onClick={() => act("mirror.flush", { stream_id: current.id })}
              >
                Flush remote index
              </Button>
              <Button
                disabled={!ready || current.content.status !== "active"}
                onClick={() =>
                  act(
                    current.content.enabled
                      ? "mirror.quiesce"
                      : "mirror.resume",
                    { stream_id: current.id },
                  )
                }
              >
                {current.content.enabled
                  ? "Pause remote index"
                  : "Resume remote index"}
              </Button>
              <Button
                disabled={
                  !ready ||
                  current.content.status === "purged" ||
                  current.content.enabled
                }
                onClick={() => act("mirror.purge", { stream_id: current.id })}
              >
                Purge paused mirror
              </Button>
            </Space>
            <Table<Batch>
              size="small"
              rowKey="id"
              dataSource={batches}
              pagination={{ pageSize: 5 }}
              scroll={{ x: 720 }}
              columns={[
                {
                  title: "Batch",
                  dataIndex: "id",
                  render: (id: string) => (
                    <Typography.Text copyable>{id}</Typography.Text>
                  ),
                },
                { title: "State", dataIndex: "status" },
                {
                  title: "Verified events",
                  render: (_, row) => row.seen.length,
                },
                { title: "Dispatches", dataIndex: "attempts" },
                { title: "Verified at", dataIndex: "last_verified_at" },
                {
                  title: "Recovery",
                  render: (_, row) => (
                    <Space>
                      <Button
                        size="small"
                        disabled={
                          !ready ||
                          current.content.status !== "active" ||
                          !row.scan_complete ||
                          row.status === "visible" ||
                          row.id !== nextPending
                        }
                        onClick={() =>
                          act("mirror.advance", {
                            stream_id: current.id,
                            retry_missing: true,
                          })
                        }
                      >
                        Retry missing
                      </Button>
                      <Button
                        size="small"
                        disabled={!ready || current.content.status !== "active"}
                        onClick={() =>
                          act("mirror.audit", {
                            stream_id: current.id,
                            batch_id: row.id,
                          })
                        }
                      >
                        Recheck receipt
                      </Button>
                    </Space>
                  ),
                },
              ]}
            />
          </>
        )}
      </Space>
    </Card>
  );
}
