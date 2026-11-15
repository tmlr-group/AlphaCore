import { useEffect, useState } from "react";
import { Alert, Button, Card, Input, Select, Space, Typography } from "antd";
import { downloadJson, operation } from "../workspace/client";
import type { Revision } from "../workspace/client";
export default function SourcePrices({
  run,
  canManage,
  canEdit,
}: {
  run: string;
  canManage: boolean;
  canEdit: boolean;
}) {
  const [catalogs, setCatalogs] = useState<Revision<{ name: string }>[]>([]),
    [selected, setSelected] = useState(""),
    [identity, setIdentity] = useState("local-prices");
  const [content, setContent] = useState(
    '{"name":"Declared prices","currency":"USD","as_of":"2026-11-15","source":"","models":[]}',
  );
  const [report, setReport] = useState<Record<string, unknown> | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const c = new AbortController();
    operation<Revision<{ name: string }>[]>("pricing.catalogs", {}, c.signal)
      .then(setCatalogs)
      .catch((e) => {
        if (!c.signal.aborted) setError(String(e));
      });
    return () => c.abort();
  }, [refresh]);
  const catalog = catalogs.find((row) => row.id === selected);
  async function estimate(freeze = false) {
    if (!catalog) return;
    setBusy(true);
    setError("");
    try {
      const result = await operation<Record<string, unknown>>(
        freeze ? "pricing.freeze" : "pricing.estimate",
        {
          run_ids: [run],
          catalog_id: catalog.id,
          version: catalog.version,
          ...(freeze ? { request_id: crypto.randomUUID() } : {}),
        },
      );
      setReport(result);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card title="Model prices and frozen estimates" size="small">
      <Space orientation="vertical" style={{ width: "100%" }}>
        {error && <Alert type="error" title={error} />}
        <Typography.Paragraph>
          Estimates use saved physical requests and an explicit catalog version.
          Provider reported costs remain separate. Missing model or cache usage
          stays unknown.
        </Typography.Paragraph>
        <Select
          aria-label="Price catalog"
          value={selected || undefined}
          placeholder="Select a declared catalog"
          onChange={setSelected}
          style={{ width: "min(360px,75vw)" }}
          options={catalogs.map((row) => ({
            value: row.id,
            label: `${row.content.name} v${row.version}`,
          }))}
        />
        <Space wrap>
          <Button disabled={busy || !catalog} onClick={() => estimate()}>
            Estimate saved requests
          </Button>
          <Button
            disabled={busy || !catalog || !canEdit}
            onClick={() => estimate(true)}
          >
            Freeze price report
          </Button>
          <Button
            disabled={!report}
            onClick={() => downloadJson("diana-price-report.json", report)}
          >
            Download price report
          </Button>
        </Space>
        {report && (
          <pre
            style={{
              maxHeight: 360,
              overflow: "auto",
              whiteSpace: "pre-wrap",
              overflowWrap: "anywhere",
            }}
          >
            {JSON.stringify(report, null, 2)}
          </pre>
        )}
        {canManage && (
          <>
            <Input
              aria-label="Price catalog ID"
              value={identity}
              onChange={(e) => setIdentity(e.target.value)}
            />
            <Input.TextArea
              aria-label="Price catalog JSON"
              value={content}
              rows={5}
              onChange={(e) => setContent(e.target.value)}
            />
            <Button
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                setError("");
                try {
                  const existing = catalogs.find((row) => row.id === identity);
                  await operation("pricing.save", {
                    catalog_id: identity,
                    expected_version: existing?.version ?? 0,
                    content: JSON.parse(content),
                    request_id: crypto.randomUUID(),
                  });
                  setRefresh((n) => n + 1);
                  setSelected(identity);
                } catch (e) {
                  setError(String(e));
                } finally {
                  setBusy(false);
                }
              }}
            >
              Save catalog version
            </Button>
          </>
        )}
      </Space>
    </Card>
  );
}
