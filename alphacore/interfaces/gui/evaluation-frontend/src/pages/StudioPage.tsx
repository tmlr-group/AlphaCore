import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import StudioExperiments from "../workspace/StudioExperiments";
import StudioEvaluations from "../workspace/StudioEvaluations";
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Col,
  Input,
  InputNumber,
  List,
  Row,
  Select,
  Space,
  Tabs,
  Tag,
  Typography,
  App,
} from "antd";
import { downloadJson, mutation, operation } from "../workspace/client";
import type { Revision } from "../workspace/client";
import { useWorkspace } from "../workspace/useWorkspace";
import AssetEvents from "../workspace/AssetEvents";

type Asset = {
  type: "text" | "chat" | "skill";
  name: string;
  folder: string;
  tags: string[];
  template?: unknown;
  references?: object;
  config?: object;
  files?: Record<string, string>;
  supply_files?: string[];
};
type Connection = {
  name: string;
  base_url: string;
  model: string;
  credential_ref: string;
  allowed_models: string[];
  capabilities: { stream: boolean; tools: boolean; structured_output: boolean };
};
type Execution = {
  id: string;
  name: string;
  status: string;
  limits: object;
  variants: { name: string; manifest: { sha256: string } }[];
  results: { name: string; content: string; usage: object; seconds: number }[];
  error?: { message: string };
};
const defaultPrompt = {
  type: "text",
  name: "New prompt",
  folder: "",
  tags: [],
  template: "Answer briefly: {{question}}",
  references: {},
  config: {},
} satisfies Asset;
const defaultConnection: Connection = {
  name: "Model connection",
  base_url: "",
  model: "",
  credential_ref: "OPENAI_API_KEY",
  allowed_models: [],
  capabilities: { stream: true, tools: false, structured_output: false },
};
const pretty = (v: unknown) => JSON.stringify(v, null, 2);

export default function StudioPage() {
  const { message } = App.useApp();
  const [params, setParams] = useSearchParams();
  const sourceQuery = params.get("source");
  const executionQuery = params.get("execution");
  const { allowed, error: accessError } = useWorkspace();
  const [assets, setAssets] = useState<Revision<Asset>[]>([]);
  const [connections, setConnections] = useState<Revision<Connection>[]>([]);
  const [profiles, setProfiles] = useState<Connection[]>([]);
  const [executions, setExecutions] = useState<Execution[]>([]);
  const [selected, setSelected] = useState<Revision<Asset> | null>(null);
  const [identity, setIdentity] = useState("prompt");
  const [asset, setAsset] = useState<Asset>(defaultPrompt);
  const [template, setTemplate] = useState(String(defaultPrompt.template));
  const [references, setReferences] = useState("{}");
  const [config, setConfig] = useState("{}");
  const [resource, setResource] = useState("SKILL.md");
  const [newResource, setNewResource] = useState("");
  const [diff, setDiff] = useState("");
  const [history, setHistory] = useState<Revision<Asset>[]>([]);
  const [label, setLabel] = useState("production");
  const [labelPrevious, setLabelPrevious] = useState(0);
  const [connectionId, setConnectionId] = useState("primary");
  const [provider, setProvider] = useState<Connection>(defaultConnection);
  const [connectionVersion, setConnectionVersion] = useState(0);
  const [promptId, setPromptId] = useState("");
  const [skillIds, setSkillIds] = useState<string[]>([]);
  const [providerId, setProviderId] = useState("");
  const [variables, setVariables] = useState('{"question":"What is 2 + 2?"}');
  const [comparison, setComparison] = useState(
    '{"question":"Compute 2 + 2; reply with the number."}',
  );
  const [compare, setCompare] = useState(true);
  const [maxTokens, setMaxTokens] = useState(128);
  const [trial, setTrial] = useState<Execution | null>(null);
  const [events, setEvents] = useState<Record<string, unknown>[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(async (signal?: AbortSignal) => {
    const [prompts, skills, c, e, grants] = await Promise.all([
      operation<Revision<Asset>[]>("assets.list", { kind: "prompt" }, signal),
      operation<Revision<Asset>[]>("assets.list", { kind: "skill" }, signal),
      operation<Revision<Connection>[]>("connections.list", {}, signal),
      operation<Execution[]>("execution.list", { kind: "trial" }, signal),
      operation<Connection[]>("connections.profiles", {}, signal),
    ]);
    setAssets([...prompts, ...skills]);
    setConnections(c);
    setProfiles(grants);
    setExecutions(e);
  }, []);
  useEffect(() => {
    const c = new AbortController();
    refresh(c.signal).catch((e) => {
      if (!c.signal.aborted) setError(String(e));
    });
    return () => c.abort();
  }, [refresh]);
  useEffect(() => {
    const controller = new AbortController();
    if (sourceQuery)
      Promise.resolve()
        .then(() =>
          operation<{ draft: Asset }>(
            "studio.open",
            { source: JSON.parse(sourceQuery) },
            controller.signal,
          ),
        )
        .then(({ draft }) => {
          setSelected(null);
          setIdentity("from-source");
          setAsset(draft);
          setTemplate(JSON.stringify(draft.template, null, 2));
          setConfig(JSON.stringify(draft.config ?? {}));
          setReferences("{}");
        })
        .catch((error) => {
          if (!controller.signal.aborted) setError(String(error));
        });
    if (executionQuery)
      operation<Execution>(
        "execution.get",
        { execution_id: executionQuery },
        controller.signal,
      )
        .then(setTrial)
        .catch((error) => {
          if (!controller.signal.aborted) setError(String(error));
        });
    return () => controller.abort();
  }, [sourceQuery, executionQuery]);
  const active = trial?.id;
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let cursor = 0;
    setEvents([]);
    async function poll() {
      try {
        const [state, page] = await Promise.all([
          operation<Execution>(
            "execution.get",
            { execution_id: active },
            controller.signal,
          ),
          operation<{ items: Record<string, unknown>[]; cursor: number }>(
            "execution.events",
            { execution_id: active, after: cursor, limit: 1000 },
            controller.signal,
          ),
        ]);
        if (controller.signal.aborted) return;
        cursor = page.cursor;
        setTrial(state);
        setEvents((old) => [...old, ...page.items].slice(-2000));
        if (["queued", "running"].includes(state.status))
          timer = setTimeout(poll, 500);
      } catch (e) {
        if (!controller.signal.aborted) setError(String(e));
      }
    }
    poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [active, trial?.status]);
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
  function edit(value: Revision<Asset> | null, type: Asset["type"] = "text") {
    setSelected(value);
    setIdentity(value?.id ?? (type === "skill" ? "skill" : "prompt"));
    const a =
      value?.content ??
      (type === "skill"
        ? {
            type,
            name: "New skill",
            folder: "",
            tags: [],
            files: { "SKILL.md": "# Runtime skill\nBe precise." },
            supply_files: ["SKILL.md"],
          }
        : defaultPrompt);
    setAsset(a);
    setTemplate(
      a.type === "chat" ? pretty(a.template) : String(a.template ?? ""),
    );
    setConfig(pretty(a.config ?? {}));
    setReferences(pretty(a.references ?? {}));
    setResource("SKILL.md");
    setDiff("");
    setHistory([]);
  }
  async function save() {
    const content =
      asset.type === "skill"
        ? asset
        : {
            ...asset,
            template: asset.type === "chat" ? JSON.parse(template) : template,
            references: JSON.parse(references),
            config: JSON.parse(config),
          };
    const value = await mutation<Revision<Asset>>("assets.save", {
      asset_id: identity,
      expected_version: selected?.version ?? 0,
      content,
    });
    edit(value);
    message.success("Asset version saved");
  }
  async function prepare() {
    const prompt = assets.find(
      (a) => a.id === promptId && a.content.type !== "skill",
    );
    const conn = connections.find((c) => c.id === providerId);
    if (!prompt || !conn)
      throw new Error("Select a saved prompt and connection.");
    const variant = (name: string, input: string) => ({
      name,
      prompt: { id: prompt.id, version: prompt.version },
      variables: JSON.parse(input),
      skills: skillIds.map((id) => ({
        id,
        version: assets.find((a) => a.id === id && a.content.type === "skill")!
          .version,
      })),
      config: {},
      connection: { id: conn.id, version: conn.version },
    });
    setTrial(
      await mutation<Execution>("trial.prepare", {
        name: `${prompt.content.name} comparison`,
        variants: [
          variant("A", variables),
          ...(compare ? [variant("B", comparison)] : []),
        ],
        limits: {
          max_calls: compare ? 2 : 1,
          max_output_tokens: maxTokens,
          deadline_seconds: 120,
        },
      }),
    );
  }
  const assetEditor = (
    <Row gutter={[16, 16]}>
      <Col xs={24} lg={8}>
        <Card
          title="Assets"
          extra={
            <Space>
              <Button onClick={() => edit(null)}>New prompt</Button>
              <Button onClick={() => edit(null, "skill")}>New skill</Button>
            </Space>
          }
        >
          <List
            dataSource={assets}
            renderItem={(a) => (
              <List.Item onClick={() => edit(a)} style={{ cursor: "pointer" }}>
                <Space>
                  <Tag>{a.content.type}</Tag>
                  <Typography.Text>{a.content.name}</Typography.Text>
                  <Typography.Text type="secondary">
                    v{a.version}
                  </Typography.Text>
                </Space>
              </List.Item>
            )}
          />
        </Card>
      </Col>
      <Col xs={24} lg={16}>
        <Card
          title={
            selected
              ? `Edit ${selected.id} · v${selected.version}`
              : "Create asset"
          }
        >
          <Space orientation="vertical" style={{ width: "100%" }}>
            <Input
              aria-label="Asset ID"
              value={identity}
              disabled={!!selected}
              onChange={(e) => setIdentity(e.target.value)}
            />
            <Input
              aria-label="Asset name"
              value={asset.name}
              onChange={(e) => setAsset({ ...asset, name: e.target.value })}
            />
            <Space wrap>
              <Input
                aria-label="Asset folder"
                placeholder="Folder"
                value={asset.folder}
                onChange={(e) => setAsset({ ...asset, folder: e.target.value })}
              />
              <Select
                mode="tags"
                aria-label="Asset tags"
                placeholder="Tags"
                value={asset.tags}
                style={{ minWidth: 200 }}
                onChange={(tags) => setAsset({ ...asset, tags })}
              />
            </Space>
            {asset.type === "skill" ? (
              <>
                <Select
                  aria-label="Skill resource"
                  value={resource}
                  options={Object.keys(asset.files ?? {}).map((f) => ({
                    value: f,
                  }))}
                  onChange={setResource}
                  style={{ width: "100%" }}
                />
                <Input.TextArea
                  aria-label="Skill resource content"
                  rows={9}
                  value={asset.files?.[resource] ?? ""}
                  onChange={(e) =>
                    setAsset({
                      ...asset,
                      files: { ...asset.files, [resource]: e.target.value },
                    })
                  }
                />
                <Space.Compact style={{ width: "100%" }}>
                  <Input
                    aria-label="New resource path"
                    placeholder="Resource path, e.g. examples/style.txt"
                    value={newResource}
                    onChange={(e) => setNewResource(e.target.value)}
                  />
                  <Button
                    onClick={() => {
                      if (newResource) {
                        setAsset({
                          ...asset,
                          files: { ...asset.files, [newResource]: "" },
                        });
                        setResource(newResource);
                        setNewResource("");
                      }
                    }}
                  >
                    Add resource
                  </Button>
                </Space.Compact>
                <Select
                  mode="multiple"
                  aria-label="Resources supplied to model"
                  value={asset.supply_files}
                  options={Object.keys(asset.files ?? {}).map((f) => ({
                    value: f,
                  }))}
                  onChange={(supply_files) =>
                    setAsset({ ...asset, supply_files })
                  }
                  style={{ width: "100%" }}
                />
                <Typography.Text type="secondary">
                  Selected resources are supplied as text. Scripts are not
                  executed.
                </Typography.Text>
                <label>
                  Import ZIP{" "}
                  <input
                    type="file"
                    accept=".zip"
                    disabled={!allowed("skills.import")}
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      if (file)
                        act(async () => {
                          if (file.size > 1024 * 1024)
                            throw new Error("ZIP must be at most 1 MiB.");
                          const bytes = new Uint8Array(
                            await file.arrayBuffer(),
                          );
                          let raw = "";
                          bytes.forEach((b) => {
                            raw += String.fromCharCode(b);
                          });
                          edit(
                            await mutation<Revision<Asset>>("skills.import", {
                              asset_id: identity,
                              expected_version: selected?.version ?? 0,
                              name: asset.name,
                              archive_base64: btoa(raw),
                            }),
                          );
                        });
                    }}
                  />
                </label>
              </>
            ) : (
              <>
                <Select
                  aria-label="Prompt format"
                  value={asset.type}
                  options={[
                    { value: "text", label: "Text prompt" },
                    { value: "chat", label: "Chat messages (JSON)" },
                  ]}
                  onChange={(type) => {
                    setAsset({ ...asset, type });
                    setTemplate(
                      type === "chat"
                        ? '[{"role":"user","content":"{{question}}"}]'
                        : "{{question}}",
                    );
                  }}
                />
                <Input.TextArea
                  aria-label="Prompt template"
                  rows={8}
                  value={template}
                  onChange={(e) => setTemplate(e.target.value)}
                />
                <Typography.Text>Composed references (JSON)</Typography.Text>
                <Input.TextArea
                  aria-label="Prompt references"
                  rows={3}
                  value={references}
                  onChange={(e) => setReferences(e.target.value)}
                />
                <Typography.Text>
                  Model and tool settings (JSON)
                </Typography.Text>
                <Input.TextArea
                  aria-label="Prompt configuration"
                  rows={3}
                  value={config}
                  onChange={(e) => setConfig(e.target.value)}
                />
              </>
            )}
            <Space wrap>
              <Button
                type="primary"
                loading={busy}
                disabled={!allowed("assets.save")}
                onClick={() => act(save)}
              >
                Save version
              </Button>
              {selected && (
                <>
                  <Button
                    onClick={() =>
                      act(async () => {
                        const h = await operation<Revision<Asset>[]>(
                          "assets.history",
                          {
                            kind: asset.type === "skill" ? "skill" : "prompt",
                            asset_id: identity,
                          },
                        );
                        setHistory(h);
                        if (selected.version > 1)
                          setDiff(
                            (
                              await operation<{ diff: string }>("assets.diff", {
                                kind:
                                  asset.type === "skill" ? "skill" : "prompt",
                                asset_id: identity,
                                before: selected.version - 1,
                                after: selected.version,
                              })
                            ).diff,
                          );
                      })
                    }
                  >
                    History and diff
                  </Button>
                  <Button
                    onClick={() => downloadJson(`${identity}.json`, asset)}
                  >
                    Export asset
                  </Button>
                </>
              )}
            </Space>
            {!!history.length && (
              <Space wrap>
                {history.map((h) => (
                  <Button key={h.version} onClick={() => edit(h)}>
                    v{h.version}
                  </Button>
                ))}
              </Space>
            )}
            {diff && (
              <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
                {diff}
              </pre>
            )}
            {selected && (
              <Space wrap>
                <Input
                  aria-label="Asset label"
                  value={label}
                  style={{ width: 140 }}
                  onChange={(e) => setLabel(e.target.value)}
                />
                <InputNumber
                  aria-label="Current label version"
                  value={labelPrevious}
                  min={0}
                  onChange={(n) => setLabelPrevious(n ?? 0)}
                />
                <Button
                  disabled={!allowed("labels.move")}
                  onClick={() =>
                    act(async () => {
                      await mutation("labels.move", {
                        kind: asset.type === "skill" ? "skill" : "prompt",
                        asset_id: identity,
                        label,
                        version: selected.version,
                        expected_version: labelPrevious,
                        protected: false,
                      });
                      setLabelPrevious(selected.version);
                      message.success(`Label moved to v${selected.version}`);
                    })
                  }
                >
                  Promote / roll back to this version
                </Button>
              </Space>
            )}
          </Space>
        </Card>
      </Col>
    </Row>
  );
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Typography.Title level={2}>Studio</Typography.Title>
      {(error || accessError) && (
        <Alert
          type="error"
          title={error || accessError}
          closable
          onClose={() => setError("")}
        />
      )}
      <Tabs
        activeKey={params.get("tab") ?? "assets"}
        onChange={(tab) =>
          setParams((previous) => {
            const next = new URLSearchParams(previous);
            next.set("tab", tab);
            return next;
          })
        }
        items={[
          {
            key: "experiments",
            label: "Frozen experiments and gates",
            children: <StudioExperiments />,
          },
          {
            key: "evaluators",
            label: "Evaluators and calibration",
            children: <StudioEvaluations />,
          },
          {
            key: "assets",
            label: "Prompts and skills",
            children: (
              <Space orientation="vertical" style={{ width: "100%" }}>
                {assetEditor}
                <AssetEvents />
              </Space>
            ),
          },
          {
            key: "connections",
            label: "Connections",
            children: (
              <Card title="Server model connections">
                <Space
                  orientation="vertical"
                  style={{ width: "100%", maxWidth: 760 }}
                >
                  <Select
                    aria-label="Saved connection"
                    placeholder="Select or create a connection"
                    options={connections.map((c) => ({
                      value: c.id,
                      label: `${c.content.name} · v${c.version}`,
                    }))}
                    onChange={(id) => {
                      const c = connections.find((v) => v.id === id)!;
                      setConnectionId(c.id);
                      setProvider(c.content);
                      setConnectionVersion(c.version);
                    }}
                    style={{ width: "100%" }}
                  />
                  {!!profiles.length && (
                    <Select
                      aria-label="Allowed provider profile"
                      placeholder="Select a server-granted provider profile"
                      options={profiles.map((profile, index) => ({
                        value: index,
                        label: profile.name,
                      }))}
                      onChange={(index) => {
                        setProvider(profiles[index]);
                        setConnectionVersion(0);
                      }}
                      style={{ width: "100%" }}
                    />
                  )}
                  <Input
                    aria-label="Connection ID"
                    value={connectionId}
                    onChange={(e) => {
                      setConnectionId(e.target.value);
                      setConnectionVersion(0);
                    }}
                  />
                  <Input
                    aria-label="Connection name"
                    value={provider.name}
                    onChange={(e) =>
                      setProvider({ ...provider, name: e.target.value })
                    }
                  />
                  <Input
                    aria-label="API base URL"
                    placeholder="https://provider.example/v1"
                    value={provider.base_url}
                    onChange={(e) =>
                      setProvider({ ...provider, base_url: e.target.value })
                    }
                  />
                  <Input
                    aria-label="Model name"
                    placeholder="Model name"
                    value={provider.model}
                    onChange={(e) =>
                      setProvider({ ...provider, model: e.target.value })
                    }
                  />
                  <Input
                    aria-label="Credential environment reference"
                    value={provider.credential_ref}
                    onChange={(e) =>
                      setProvider({
                        ...provider,
                        credential_ref: e.target.value,
                      })
                    }
                  />
                  <Select
                    mode="tags"
                    aria-label="Allowed models"
                    placeholder="Allowed models"
                    value={provider.allowed_models}
                    onChange={(allowed_models) =>
                      setProvider({ ...provider, allowed_models })
                    }
                    style={{ width: "100%" }}
                  />
                  <Space wrap>
                    {(["stream", "tools", "structured_output"] as const).map(
                      (k) => (
                        <Checkbox
                          key={k}
                          checked={provider.capabilities[k]}
                          onChange={(e) =>
                            setProvider({
                              ...provider,
                              capabilities: {
                                ...provider.capabilities,
                                [k]: e.target.checked,
                              },
                            })
                          }
                        >
                          {k.replaceAll("_", " ")}
                        </Checkbox>
                      ),
                    )}
                  </Space>
                  <Typography.Text type="secondary">
                    Configure the credential on the server using this
                    environment reference. Verify provider capabilities before
                    enabling them.
                  </Typography.Text>
                  <Button
                    type="primary"
                    disabled={!allowed("connections.save")}
                    onClick={() =>
                      act(async () => {
                        const c = await mutation<Revision<Connection>>(
                          "connections.save",
                          {
                            connection_id: connectionId,
                            expected_version: connectionVersion,
                            content: provider,
                          },
                        );
                        setConnectionVersion(c.version);
                        message.success("Connection saved");
                      })
                    }
                  >
                    Save connection
                  </Button>
                </Space>
              </Card>
            ),
          },
          {
            key: "trials",
            label: "Controlled trials",
            children: (
              <Space orientation="vertical" style={{ width: "100%" }}>
                <Card title="Prepare frozen variants">
                  <Space orientation="vertical" style={{ width: "100%" }}>
                    <Select
                      aria-label="Trial prompt"
                      placeholder="Saved prompt"
                      value={promptId || undefined}
                      options={assets
                        .filter((a) => a.content.type !== "skill")
                        .map((a) => ({
                          value: a.id,
                          label: `${a.content.name} · v${a.version}`,
                        }))}
                      onChange={setPromptId}
                      style={{ width: "100%" }}
                    />
                    <Select
                      mode="multiple"
                      aria-label="Trial runtime skills"
                      placeholder="Runtime skills"
                      value={skillIds}
                      options={assets
                        .filter((a) => a.content.type === "skill")
                        .map((a) => ({
                          value: a.id,
                          label: `${a.content.name} · v${a.version}`,
                        }))}
                      onChange={setSkillIds}
                      style={{ width: "100%" }}
                    />
                    <Select
                      aria-label="Trial connection"
                      placeholder="Connection"
                      value={providerId || undefined}
                      options={connections.map((c) => ({
                        value: c.id,
                        label: c.content.name,
                      }))}
                      onChange={setProviderId}
                      style={{ width: "100%" }}
                    />
                    <Row gutter={[16, 16]}>
                      <Col xs={24} md={12}>
                        <Typography.Text>
                          Variant A variables (JSON)
                        </Typography.Text>
                        <Input.TextArea
                          aria-label="Variant A variables"
                          rows={5}
                          value={variables}
                          onChange={(e) => setVariables(e.target.value)}
                        />
                      </Col>
                      <Col xs={24} md={12}>
                        <Checkbox
                          checked={compare}
                          onChange={(e) => setCompare(e.target.checked)}
                        >
                          Compare variant B
                        </Checkbox>
                        <Input.TextArea
                          aria-label="Variant B variables"
                          rows={5}
                          disabled={!compare}
                          value={comparison}
                          onChange={(e) => setComparison(e.target.value)}
                        />
                      </Col>
                    </Row>
                    <Space wrap>
                      <Typography.Text>Output tokens per call</Typography.Text>
                      <InputNumber
                        aria-label="Trial output token budget"
                        min={1}
                        max={4096}
                        value={maxTokens}
                        onChange={(n) => setMaxTokens(n ?? 128)}
                      />
                      <Tag>{compare ? 2 : 1} calls maximum · 120 seconds</Tag>
                      <Button
                        type="primary"
                        disabled={!allowed("trial.prepare")}
                        loading={busy}
                        onClick={() => act(prepare)}
                      >
                        Prepare trial
                      </Button>
                    </Space>
                  </Space>
                </Card>
                {trial && (
                  <Card
                    title={`${trial.name} · ${trial.status}`}
                    extra={
                      <Space wrap>
                        <Button
                          disabled={
                            trial.status !== "prepared" ||
                            !allowed("execution.start")
                          }
                          onClick={() =>
                            act(async () => {
                              await mutation("execution.start", {
                                execution_id: trial.id,
                              });
                              setTrial(
                                await operation<Execution>("execution.get", {
                                  execution_id: trial.id,
                                }),
                              );
                            })
                          }
                        >
                          Run admitted trial
                        </Button>
                        <Button
                          disabled={
                            !["prepared", "queued", "running"].includes(
                              trial.status,
                            ) || !allowed("execution.cancel")
                          }
                          onClick={() =>
                            act(async () => {
                              await mutation("execution.cancel", {
                                execution_id: trial.id,
                              });
                              setTrial(
                                await operation<Execution>("execution.get", {
                                  execution_id: trial.id,
                                }),
                              );
                            })
                          }
                        >
                          Cancel
                        </Button>
                        <Button
                          onClick={() =>
                            downloadJson(`trial-${trial.id}.json`, {
                              ...trial,
                              events,
                            })
                          }
                        >
                          Export trial
                        </Button>
                      </Space>
                    }
                  >
                    <Space orientation="vertical" style={{ width: "100%" }}>
                      {trial.error && (
                        <Alert type="error" title={trial.error.message} />
                      )}
                      <Row gutter={[16, 16]}>
                        {trial.variants.map((v) => (
                          <Col key={v.name} xs={24} md={12}>
                            <Card size="small" title={v.name}>
                              <Typography.Text
                                type="secondary"
                                style={{ overflowWrap: "anywhere" }}
                              >
                                Frozen digest {v.manifest.sha256}
                              </Typography.Text>
                              <pre
                                style={{
                                  whiteSpace: "pre-wrap",
                                  overflowWrap: "anywhere",
                                }}
                              >
                                {trial.results.find((r) => r.name === v.name)
                                  ?.content ??
                                  (trial.status === "prepared"
                                    ? "Ready for explicit dispatch"
                                    : "Waiting for retained output")}
                              </pre>
                              {trial.results
                                .filter((r) => r.name === v.name)
                                .map((r) => (
                                  <Typography.Text key={r.name}>
                                    {r.seconds.toFixed(2)} s · usage{" "}
                                    {JSON.stringify(r.usage)}
                                  </Typography.Text>
                                ))}
                              <Button
                                disabled={
                                  busy ||
                                  trial.status !== "completed" ||
                                  !allowed("trial.select")
                                }
                                onClick={() =>
                                  act(async () => {
                                    const selected = await mutation<Revision>(
                                      "trial.select",
                                      {
                                        trial_id: trial.id,
                                        variant_name: v.name,
                                        selection_id: trial.id + ":" + v.name,
                                        expected_version: 0,
                                      },
                                    );
                                    setParams((previous) => {
                                      const next = new URLSearchParams(
                                        previous,
                                      );
                                      next.set("tab", "experiments");
                                      next.set("selection", selected.id);
                                      return next;
                                    });
                                  })
                                }
                              >
                                Save variant and open experiment
                              </Button>
                            </Card>
                          </Col>
                        ))}
                      </Row>
                      <details>
                        <summary>
                          Retained generation events ({events.length})
                        </summary>
                        <pre
                          style={{
                            maxHeight: 300,
                            overflow: "auto",
                            whiteSpace: "pre-wrap",
                          }}
                        >
                          {events.map(pretty).join("\n")}
                        </pre>
                      </details>
                    </Space>
                  </Card>
                )}
                <Card title="Retained trials">
                  <List
                    dataSource={executions}
                    renderItem={(e) => (
                      <List.Item
                        actions={[
                          <Button key="open" onClick={() => setTrial(e)}>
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
            ),
          },
        ]}
      />
    </Space>
  );
}
