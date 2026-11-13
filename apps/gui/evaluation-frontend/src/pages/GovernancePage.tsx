import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  App,
  Button,
  Card,
  Descriptions,
  Input,
  List,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Typography,
} from "antd";
import { listRuns } from "../api";
import {
  downloadJson,
  mutation,
  operation,
  workspaceJson,
} from "../workspace/client";
import { useWorkspace } from "../workspace/useWorkspace";
import ExportPanel from "../workspace/ExportPanel";

type Member = { subject: string; username: string; role: string };
type Doctor = {
  database: string;
  schema_version: number;
  profile: string;
  identity: string;
  pending_reconciliation: number;
  capabilities: Record<string, string>;
};
type Preview = {
  sha256: string;
  run_ids: string[];
  bytes: number;
  files: Record<string, string>;
  blockers: unknown[];
  frozen_input_policy: string;
};
type ExportPage = {
  content: string;
  cursor: number | null;
  watermark: string;
  total: number;
  count: number;
  completeness: string;
  sha256: string;
};
const roles = ["viewer", "reviewer", "editor", "admin"];

export default function GovernancePage() {
  const { modal } = App.useApp();
  const { capability, allowed, error: accessError } = useWorkspace();
  const [doctor, setDoctor] = useState<Doctor | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [runs, setRuns] = useState<string[]>([]);
  const [selectedRuns, setSelectedRuns] = useState<string[]>([]);
  const [username, setUsername] = useState("");
  const [role, setRole] = useState("viewer");
  const [invitation, setInvitation] = useState("");
  const [keyScopes, setKeyScopes] = useState(["read"]);
  const [key, setKey] = useState<{
    token: string;
    credential_id: string;
  } | null>(null);
  const [revokeId, setRevokeId] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [backup, setBackup] = useState<{
    id: string;
    sha256: string;
    state: string;
  } | null>(null);
  const [exportState, setExportState] = useState<{
    pages: ExportPage[];
    cursor: number | null;
    watermark: string;
    runs: string[];
  } | null>(null);
  const [history, setHistory] = useState<Record<string, unknown>[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(async (signal?: AbortSignal) => {
    setDoctor(await operation<Doctor>("governance.doctor", {}, signal));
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
  async function act(action: () => Promise<unknown>) {
    setError("");
    setBusy(true);
    try {
      await action();
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function nextPage() {
    const page = await operation<ExportPage>("export.cohort", {
      run_ids: exportState?.runs ?? selectedRuns,
      format: "json",
      after: exportState?.cursor ?? 0,
      limit: 100,
      watermark: exportState?.watermark ?? null,
    });
    setExportState((old) => ({
      pages: [...(old?.pages ?? []), page],
      cursor: page.cursor,
      watermark: page.watermark,
      runs: old?.runs ?? selectedRuns,
    }));
  }
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Typography.Title level={2}>Workspace governance</Typography.Title>
      {(error || accessError) && (
        <Alert
          type="error"
          title={error || accessError}
          closable
          onClose={() => setError("")}
        />
      )}
      <Tabs
        items={[
          {
            key: "status",
            label: "Status and capabilities",
            children: (
              <Card
                title="Native deployment doctor"
                extra={
                  <Button onClick={() => act(() => refresh())}>
                    Refresh status
                  </Button>
                }
              >
                {doctor && (
                  <>
                    <Descriptions
                      column={{ xs: 1, md: 3 }}
                      items={[
                        {
                          key: "profile",
                          label: "Profile",
                          children: doctor.profile,
                        },
                        {
                          key: "database",
                          label: "Workspace database",
                          children: doctor.database,
                        },
                        {
                          key: "schema",
                          label: "Schema",
                          children: doctor.schema_version,
                        },
                        {
                          key: "identity",
                          label: "Identity",
                          children: doctor.identity,
                        },
                        {
                          key: "pending",
                          label: "Unresolved deliveries",
                          children: doctor.pending_reconciliation,
                        },
                      ]}
                    />
                    <Table
                      size="small"
                      pagination={false}
                      dataSource={Object.entries(doctor.capabilities).map(
                        ([name, state]) => ({ name, state }),
                      )}
                      rowKey="name"
                      columns={[
                        {
                          title: "Capability",
                          dataIndex: "name",
                          render: (v) => String(v).replaceAll("_", " "),
                        },
                        {
                          title: "Supported state",
                          dataIndex: "state",
                          render: (v) => (
                            <Tag>{String(v).replaceAll("_", " ")}</Tag>
                          ),
                        },
                      ]}
                    />
                  </>
                )}
              </Card>
            ),
          },
          {
            key: "access",
            label: "Members and keys",
            children: (
              <Space orientation="vertical" style={{ width: "100%" }}>
                {capability?.workspace.profile === "local" ? (
                  <Alert
                    type="info"
                    title="This server uses the explicit local single-user profile. Enable an identity directory when starting the server to manage members and scoped keys."
                  />
                ) : (
                  <>
                    <Card
                      title="Members"
                      extra={
                        <Button
                          disabled={!allowed("history.list")}
                          onClick={() =>
                            act(async () =>
                              setMembers(
                                await workspaceJson<Member[]>(
                                  "/api/auth/members",
                                ),
                              ),
                            )
                          }
                        >
                          Load members
                        </Button>
                      }
                    >
                      <List
                        dataSource={members}
                        renderItem={(m) => (
                          <List.Item
                            actions={[
                              <Select
                                key="role"
                                aria-label={`Role for ${m.username}`}
                                value={m.role}
                                disabled={!allowed("history.list")}
                                options={roles.map((value) => ({ value }))}
                                onChange={(value) =>
                                  act(async () => {
                                    await workspaceJson(
                                      "/api/auth/members/role",
                                      {
                                        method: "POST",
                                        headers: {
                                          "Content-Type": "application/json",
                                        },
                                        body: JSON.stringify({
                                          subject: m.subject,
                                          role: value,
                                        }),
                                      },
                                    );
                                    setMembers(
                                      await workspaceJson<Member[]>(
                                        "/api/auth/members",
                                      ),
                                    );
                                  })
                                }
                              />,
                            ]}
                          >
                            {m.username}
                          </List.Item>
                        )}
                      />
                      <Space wrap>
                        <Input
                          aria-label="Invite username"
                          placeholder="Username to invite"
                          value={username}
                          onChange={(e) => setUsername(e.target.value)}
                        />
                        <Select
                          aria-label="Invitation role"
                          value={role}
                          options={roles.map((value) => ({ value }))}
                          onChange={setRole}
                        />
                        <Button
                          disabled={!allowed("history.list")}
                          onClick={() =>
                            act(async () => {
                              const i = await workspaceJson<{ token: string }>(
                                "/api/auth/invitations",
                                {
                                  method: "POST",
                                  headers: {
                                    "Content-Type": "application/json",
                                  },
                                  body: JSON.stringify({ username, role }),
                                },
                              );
                              setInvitation(i.token);
                            })
                          }
                        >
                          Create invitation
                        </Button>
                      </Space>
                      {invitation && (
                        <Alert
                          type="info"
                          title="One-use invitation token"
                          description={
                            <Typography.Text copyable>
                              {invitation}
                            </Typography.Text>
                          }
                          closable
                          onClose={() => setInvitation("")}
                        />
                      )}
                    </Card>
                    <Card title="Scoped service keys">
                      <Space orientation="vertical" style={{ width: "100%" }}>
                        <Select
                          mode="multiple"
                          aria-label="Service key scopes"
                          value={keyScopes}
                          options={(capability?.workspace.scopes ?? []).map(
                            (value) => ({ value }),
                          )}
                          onChange={setKeyScopes}
                          style={{ width: "100%" }}
                        />
                        <Button
                          disabled={!allowed("history.list")}
                          onClick={() =>
                            act(async () =>
                              setKey(
                                await workspaceJson("/api/auth/keys", {
                                  method: "POST",
                                  headers: {
                                    "Content-Type": "application/json",
                                  },
                                  body: JSON.stringify({
                                    scopes: keyScopes,
                                    ttl: 86400,
                                  }),
                                }),
                              ),
                            )
                          }
                        >
                          Create key · expires in 24 hours
                        </Button>
                        {key && (
                          <Alert
                            type="info"
                            title="Save this key now; it is shown once"
                            description={
                              <Space orientation="vertical">
                                <Typography.Text copyable>
                                  {key.token}
                                </Typography.Text>
                                <Typography.Text>
                                  Credential ID: {key.credential_id}
                                </Typography.Text>
                              </Space>
                            }
                            closable
                            onClose={() => setKey(null)}
                          />
                        )}
                        <Space wrap>
                          <Input
                            aria-label="Credential ID to revoke"
                            placeholder="Credential ID"
                            value={revokeId}
                            onChange={(e) => setRevokeId(e.target.value)}
                          />
                          <Button
                            danger
                            disabled={!allowed("history.list") || !revokeId}
                            onClick={() =>
                              act(async () => {
                                await workspaceJson("/api/auth/keys/revoke", {
                                  method: "POST",
                                  headers: {
                                    "Content-Type": "application/json",
                                  },
                                  body: JSON.stringify({
                                    credential_id: revokeId,
                                  }),
                                });
                                setRevokeId("");
                              })
                            }
                          >
                            Revoke credential
                          </Button>
                        </Space>
                        <Typography.Text type="secondary">
                          To rotate a key, create its replacement, update the
                          client, then revoke the previous credential.
                          Attribution remains in operation history.
                        </Typography.Text>
                      </Space>
                    </Card>
                  </>
                )}
              </Space>
            ),
          },
          {
            key: "evidence",
            label: "Export and recovery",
            children: (
              <Space orientation="vertical" style={{ width: "100%" }}>
                <Card title="Select evidence">
                  <Select
                    mode="multiple"
                    aria-label="Governance runs"
                    placeholder="Saved runs"
                    value={selectedRuns}
                    options={runs.map((value) => ({ value }))}
                    onChange={(value) => {
                      setSelectedRuns(value);
                      setPreview(null);
                      setExportState(null);
                      setBackup(null);
                    }}
                    style={{ width: "100%" }}
                  />
                </Card>
                <Card title="Public cohort export">
                  <Space orientation="vertical" style={{ width: "100%" }}>
                    <Typography.Text>
                      Public solving and review fields only. Each page is bound
                      to the same source watermark; changed source data requires
                      a new export.
                    </Typography.Text>
                    <Space wrap>
                      <Button
                        disabled={
                          !selectedRuns.length ||
                          busy ||
                          exportState?.cursor === null
                        }
                        onClick={() => act(nextPage)}
                      >
                        {exportState ? "Read next page" : "Start export"}
                      </Button>
                      <Button onClick={() => setExportState(null)}>
                        Reset selection
                      </Button>
                      <Button
                        disabled={!exportState}
                        onClick={() =>
                          exportState &&
                          downloadJson("cohort-export.json", {
                            schema: "diana.public-cohort.v1",
                            run_ids: exportState.runs,
                            watermark: exportState.watermark,
                            complete: exportState.cursor === null,
                            next_cursor: exportState.cursor,
                            pages: exportState.pages,
                          })
                        }
                      >
                        Download retained pages
                      </Button>
                    </Space>
                    {exportState && (
                      <Typography.Text>
                        {exportState.pages.reduce((n, p) => n + p.count, 0)} /{" "}
                        {exportState.pages[0].total} observations ·{" "}
                        {exportState.cursor === null
                          ? "complete"
                          : "partial; continue with the same watermark"}
                      </Typography.Text>
                    )}
                  </Space>
                </Card>
                <ExportPanel runs={selectedRuns} />
                <Card title="Coordinated private backup">
                  <Space orientation="vertical" style={{ width: "100%" }}>
                    <Typography.Text>
                      Includes selected source artifacts, private scoring
                      inputs, accepted reviews, frozen cases, assets, dashboards
                      and the configured credential authority. Store this
                      private bundle securely.
                    </Typography.Text>
                    <Button
                      disabled={!allowed("backup.create")}
                      loading={busy}
                      onClick={() =>
                        act(async () =>
                          setBackup(
                            await mutation("backup.create", {
                              run_ids: selectedRuns,
                            }),
                          ),
                        )
                      }
                    >
                      Create bounded backup
                    </Button>
                    {backup && (
                      <>
                        <Typography.Text style={{ overflowWrap: "anywhere" }}>
                          {backup.state} · digest {backup.sha256}
                        </Typography.Text>
                        <Button
                          disabled={!allowed("backup.download")}
                          onClick={() =>
                            act(async () =>
                              downloadJson(
                                `backup-${backup.id}.private.json`,
                                await operation("backup.download", {
                                  backup_id: backup.id,
                                }),
                              ),
                            )
                          }
                        >
                          Download private bundle
                        </Button>
                      </>
                    )}
                    <Typography.Text type="secondary">
                      Restore to a new empty directory using the server operator
                      command. Existing live state is never overwritten.
                    </Typography.Text>
                  </Space>
                </Card>
                <Card title="Retention preview">
                  <Space orientation="vertical" style={{ width: "100%" }}>
                    <Button
                      disabled={
                        !allowed("retention.preview") || !selectedRuns.length
                      }
                      onClick={() =>
                        act(async () =>
                          setPreview(
                            await operation("retention.preview", {
                              run_ids: selectedRuns,
                            }),
                          ),
                        )
                      }
                    >
                      Preview lifecycle impact
                    </Button>
                    {preview && (
                      <>
                        <Typography.Text>
                          {Object.keys(preview.files).length} files ·{" "}
                          {preview.bytes} bytes ·{" "}
                          {preview.frozen_input_policy.replaceAll("_", " ")}
                        </Typography.Text>
                        {preview.blockers.length > 0 && (
                          <Alert
                            type="warning"
                            title="Dependencies block deletion"
                            description={
                              <pre style={{ whiteSpace: "pre-wrap" }}>
                                {JSON.stringify(preview.blockers, null, 2)}
                              </pre>
                            }
                          />
                        )}
                        <Button
                          danger
                          disabled={
                            !allowed("retention.apply") ||
                            !!preview.blockers.length
                          }
                          onClick={() =>
                            modal.confirm({
                              title: "Apply the checked retention preview?",
                              content: `Delete source files for ${preview.run_ids.join(", ")}. Frozen inputs remain retained.`,
                              okText: "Delete selected source files",
                              okButtonProps: { danger: true },
                              onOk: () =>
                                act(async () => {
                                  await mutation("retention.apply", {
                                    preview,
                                    confirm: true,
                                  });
                                  setPreview(null);
                                }),
                            })
                          }
                        >
                          Apply preview
                        </Button>
                      </>
                    )}
                  </Space>
                </Card>
              </Space>
            ),
          },
          {
            key: "history",
            label: "Operation history",
            children: (
              <Card
                title="Accepted native operations"
                extra={
                  <Button
                    disabled={!allowed("history.list")}
                    onClick={() =>
                      act(async () =>
                        setHistory(
                          (
                            await operation<{
                              items: Record<string, unknown>[];
                            }>("history.list")
                          ).items,
                        ),
                      )
                    }
                  >
                    Load history
                  </Button>
                }
              >
                <Table
                  size="small"
                  scroll={{ x: 700 }}
                  rowKey={(_, i) => String(i)}
                  dataSource={history}
                  columns={[
                    "sequence",
                    "operation",
                    "subject",
                    "credential_id",
                    "created_at",
                  ].map((dataIndex) => ({
                    title: dataIndex.replaceAll("_", " "),
                    dataIndex,
                  }))}
                />
              </Card>
            ),
          },
        ]}
      />
    </Space>
  );
}
