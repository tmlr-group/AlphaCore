import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import {
  Alert,
  Button,
  Card,
  Input,
  List,
  Select,
  Space,
  Tag,
  Typography,
} from "antd";
import { operation } from "../workspace/client";
import type { Source } from "./model";

type Media = {
  id: string;
  name: string | string[];
  kind: string;
  state: string;
  mime?: string;
  preview?: boolean;
  data_base64?: string;
};
type Page = {
  data_base64: string;
  sha256: string;
  bytes: number;
  next_offset: number | null;
};
const bytes = (value: string) =>
  Uint8Array.from(atob(value), (c) => c.charCodeAt(0));
function save(
  raw: Uint8Array[],
  name: string,
  mime = "application/octet-stream",
) {
  const url = URL.createObjectURL(
    new Blob(
      raw.map((row) => new Uint8Array(row)),
      { type: mime },
    ),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export default function SourceIO({
  source,
  canEdit,
}: {
  source: Source;
  canEdit: boolean;
}) {
  const [items, setItems] = useState<Media[]>([]),
    [media, setMedia] = useState<Media | null>(null);
  const [url, setUrl] = useState("");
  const [path, setPath] = useState('["raw_output"]'),
    [chunks, setChunks] = useState<Uint8Array[]>([]),
    [page, setPage] = useState<Page | null>(null);
  const [search, setSearch] = useState(""),
    [view, setView] = useState("raw");
  const [rightPath, setRightPath] = useState('["predicted"]');
  const [rightSource, setRightSource] = useState("");
  const [comparison, setComparison] = useState<unknown>(null);
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [refresh, setRefresh] = useState(0);
  const control = useRef<AbortController | null>(null);
  useEffect(() => {
    const abort = new AbortController();
    operation<{ items: Media[] }>("media.list", { source }, abort.signal)
      .then((r) => setItems(r.items))
      .catch((e) => {
        if (!abort.signal.aborted) setError(String(e));
      });
    return () => {
      abort.abort();
      control.current?.abort();
    };
  }, [source, refresh]);
  useEffect(() => {
    if (!media?.data_base64 || !media.preview) {
      setUrl("");
      return;
    }
    const link = URL.createObjectURL(
      new Blob([bytes(media.data_base64)], { type: media.mime }),
    );
    setUrl(link);
    return () => URL.revokeObjectURL(link);
  }, [media]);
  async function act(work: (signal: AbortSignal) => Promise<void>) {
    setBusy(true);
    setError("");
    const c = new AbortController();
    control.current = c;
    try {
      await work(c.signal);
    } catch (e) {
      if (!c.signal.aborted) setError(String(e));
    } finally {
      if (!c.signal.aborted) setBusy(false);
    }
  }
  const raw = new TextDecoder().decode(
    Uint8Array.from(chunks.flatMap((row) => Array.from(row))),
  );
  let displayed = raw.slice(0, 262144);
  if (view === "structured") {
    try {
      displayed = JSON.stringify(JSON.parse(displayed), null, 2);
    } catch {
      /* A partial payload keeps its exact text. */
    }
  }
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      {error && (
        <Alert
          type="error"
          title={error}
          closable
          onClose={() => setError("")}
        />
      )}
      <Card title="Large public payloads" size="small">
        <Space orientation="vertical" style={{ width: "100%" }}>
          <Typography.Text>
            Read a public JSON path in bounded pages. Downloads preserve the
            complete projected payload.
          </Typography.Text>
          <Input
            aria-label="Public payload path"
            value={path}
            disabled={busy}
            onChange={(e) => {
              setPath(e.target.value);
              setPage(null);
              setChunks([]);
            }}
          />
          <Space wrap>
            <Button
              disabled={busy}
              onClick={() =>
                act(async (signal) => {
                  const value = await operation<Page>(
                    "payload.read",
                    { source, path: JSON.parse(path) },
                    signal,
                  );
                  setPage(value);
                  setChunks([bytes(value.data_base64)]);
                })
              }
            >
              Read public payload
            </Button>
            <Button
              disabled={
                busy ||
                page?.next_offset == null ||
                chunks.reduce((n, c) => n + c.length, 0) >= 262144
              }
              onClick={() =>
                act(async (signal) => {
                  const value = await operation<Page>(
                    "payload.read",
                    {
                      source,
                      path: JSON.parse(path),
                      offset: page!.next_offset,
                      expected_sha256: page!.sha256,
                    },
                    signal,
                  );
                  setPage(value);
                  setChunks((old) => [...old, bytes(value.data_base64)]);
                })
              }
            >
              Read next payload page
            </Button>
            <Button
              disabled={busy}
              onClick={() =>
                act(async (signal) => {
                  const selected = JSON.parse(path);
                  let value = await operation<Page>(
                    "payload.read",
                    { source, path: selected },
                    signal,
                  );
                  const loaded = [bytes(value.data_base64)];
                  const digest = value.sha256;
                  while (value.next_offset !== null) {
                    value = await operation<Page>(
                      "payload.read",
                      {
                        source,
                        path: selected,
                        offset: value.next_offset,
                        expected_sha256: digest,
                      },
                      signal,
                    );
                    loaded.push(bytes(value.data_base64));
                  }
                  save(loaded, "diana-public-payload.txt", "text/plain");
                })
              }
            >
              Download full public payload
            </Button>
            <Button
              disabled={!raw}
              onClick={() => navigator.clipboard.writeText(raw)}
            >
              Copy loaded payload
            </Button>
            <Select
              aria-label="Public payload view"
              value={view}
              onChange={setView}
              options={[
                { value: "raw", label: "Raw" },
                { value: "structured", label: "Structured JSON" },
                { value: "markdown", label: "Markdown source" },
              ]}
              style={{ width: 180 }}
            />
            <Input
              aria-label="Search public payload"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Find in loaded text"
              style={{ maxWidth: 260 }}
            />
          </Space>
          {page && (
            <Typography.Text>
              {raw.length} loaded characters · {page.bytes} total bytes ·{" "}
              {page.next_offset === null ? "Complete" : "Partial"}
              {search
                ? ` · ${raw.includes(search) ? "Text found" : "No match in loaded text"}`
                : ""}
            </Typography.Text>
          )}
          {view === "markdown" ? (
            <div
              style={{
                maxHeight: 360,
                overflow: "auto",
                overflowWrap: "anywhere",
              }}
            >
              <Markdown
                skipHtml
                urlTransform={() => undefined}
                components={{
                  img: ({ alt }) => <span>[Image reference: {alt}]</span>,
                  a: ({ children }) => <span>{children}</span>,
                }}
              >
                {displayed}
              </Markdown>
            </div>
          ) : (
            <pre
              style={{
                whiteSpace: "pre-wrap",
                overflowWrap: "anywhere",
                maxHeight: 360,
                overflow: "auto",
              }}
            >
              {displayed}
            </pre>
          )}
          <Input
            aria-label="Comparison payload path"
            value={rightPath}
            onChange={(e) => setRightPath(e.target.value)}
          />
          <Input
            aria-label="Comparison source reference"
            placeholder="Optional other source JSON; empty uses current source"
            value={rightSource}
            onChange={(e) => setRightSource(e.target.value)}
          />
          <Button
            disabled={busy}
            onClick={() =>
              act(async (signal) =>
                setComparison(
                  await operation(
                    "payload.compare",
                    {
                      left: { source, path: JSON.parse(path) },
                      right: {
                        source: rightSource ? JSON.parse(rightSource) : source,
                        path: JSON.parse(rightPath),
                      },
                    },
                    signal,
                  ),
                ),
              )
            }
          >
            Compare public payloads
          </Button>
          {comparison != null && (
            <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
              {JSON.stringify(comparison, null, 2)}
            </pre>
          )}
        </Space>
      </Card>
      <Card title="Source media and attachments" size="small">
        <Typography.Paragraph>
          Local attachments and captured data are checked when opened. Remote
          URLs are not fetched. Uploaded supplements remain distinct from
          captured inputs.
        </Typography.Paragraph>
        <List
          dataSource={items}
          renderItem={(item) => (
            <List.Item
              actions={[
                <Button
                  key="open"
                  disabled={busy || item.state === "remote_not_fetched"}
                  onClick={() =>
                    act(async (signal) =>
                      setMedia(
                        await operation<Media>(
                          "media.read",
                          { source, media_id: item.id },
                          signal,
                        ),
                      ),
                    )
                  }
                >
                  Open attachment
                </Button>,
              ]}
            >
              <Space wrap style={{ minWidth: 0 }}>
                <Typography.Text style={{ overflowWrap: "anywhere" }}>
                  {Array.isArray(item.name) ? item.name.join(" / ") : item.name}
                </Typography.Text>
                <Tag>{item.kind}</Tag>
                <Tag>{item.state}</Tag>
              </Space>
            </List.Item>
          )}
        />
        {canEdit && (
          <input
            aria-label="Upload source supplement"
            type="file"
            disabled={busy}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (!file) return;
              if (file.size > 4 * 1024 * 1024) {
                setError("Uploads are limited to 4 MiB");
                return;
              }
              act(async (signal) => {
                const content = new Uint8Array(await file.arrayBuffer());
                let encoded = "";
                for (const c of content) encoded += String.fromCharCode(c);
                await operation(
                  "media.upload",
                  {
                    source,
                    name: file.name,
                    data_base64: btoa(encoded),
                    request_id: crypto.randomUUID(),
                  },
                  signal,
                );
                setRefresh((n) => n + 1);
              });
            }}
          />
        )}
        {media && (
          <Space orientation="vertical" style={{ width: "100%" }}>
            <Tag>{media.state}</Tag>
            {url && media.mime?.startsWith("image/") && (
              <img
                src={url}
                alt="Selected source attachment"
                style={{ maxWidth: "100%", maxHeight: 420 }}
              />
            )}
            {url && media.mime?.startsWith("audio/") && (
              <audio src={url} controls preload="none" />
            )}
            {url && media.mime?.startsWith("video/") && (
              <video
                src={url}
                controls
                preload="none"
                style={{ maxWidth: "100%", maxHeight: 420 }}
              />
            )}
            {media.data_base64 && (
              <Button
                onClick={() =>
                  save([bytes(media.data_base64!)], "diana-attachment.bin")
                }
              >
                Download checked attachment
              </Button>
            )}
          </Space>
        )}
      </Card>
    </Space>
  );
}
