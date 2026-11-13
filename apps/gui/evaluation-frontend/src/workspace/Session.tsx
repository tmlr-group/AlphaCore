import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Input,
  Modal,
  Select,
  Space,
  Tag,
  Typography,
} from "antd";
import { workspaceJson } from "./client";
import type { Principal, Workspace } from "./client";

export default function Session() {
  const [profile, setProfile] = useState("local");
  const [principal, setPrincipal] = useState<Principal | null>(null);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [open, setOpen] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [invitation, setInvitation] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(async () => {
    const config = await workspaceJson<{
      profile: string;
      default_workspace: string;
    }>("/api/auth/config");
    setProfile(config.profile);
    if (!sessionStorage.getItem("diana.auth.workspace"))
      sessionStorage.setItem("diana.auth.workspace", config.default_workspace);
    if (
      config.profile === "local" ||
      sessionStorage.getItem("diana.auth.token")
    ) {
      const session = await workspaceJson<{
        principal: Principal;
        workspaces: Workspace[];
      }>("/api/auth/session");
      setPrincipal(session.principal);
      setWorkspaces(session.workspaces);
    }
  }, []);
  useEffect(() => {
    refresh().catch(() => {
      setPrincipal(null);
    });
  }, [refresh]);

  async function login() {
    setBusy(true);
    setError("");
    try {
      if (invitation.trim()) {
        await workspaceJson("/api/auth/invitations/accept", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ token: invitation.trim(), password }),
        });
        setInvitation("");
      }
      const session = await workspaceJson<{
        token: string;
        workspaces: Workspace[];
      }>("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      sessionStorage.setItem("diana.auth.token", session.token);
      if (session.workspaces[0])
        sessionStorage.setItem(
          "diana.auth.workspace",
          session.workspaces[0].id,
        );
      setPassword("");
      setOpen(false);
      location.assign("/research");
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function logout() {
    try {
      await workspaceJson("/api/auth/logout", { method: "POST" });
    } finally {
      sessionStorage.removeItem("diana.auth.token");
      sessionStorage.removeItem("diana.auth.workspace");
      location.assign("/research");
    }
  }

  return (
    <Space wrap>
      {principal && (
        <>
          <Tag>
            {principal.label} · {principal.role}
          </Tag>
          <Select
            aria-label="Workspace"
            size="small"
            value={principal.workspace_id}
            options={workspaces.map((w) => ({ value: w.id, label: w.name }))}
            style={{ minWidth: 130 }}
            onChange={(value) => {
              sessionStorage.setItem("diana.auth.workspace", value);
              location.assign("/research");
            }}
          />
        </>
      )}
      {profile === "multi_user" &&
        (principal ? (
          <Button size="small" onClick={logout}>
            Sign out
          </Button>
        ) : (
          <Button size="small" onClick={() => setOpen(true)}>
            Sign in
          </Button>
        ))}
      {profile === "local" && (
        <Typography.Text style={{ color: "#cbd5e1", fontSize: 12 }}>
          Local workspace
        </Typography.Text>
      )}
      <Modal
        title="Sign in to the research workspace"
        open={open}
        onCancel={() => {
          setOpen(false);
          setPassword("");
        }}
        onOk={login}
        confirmLoading={busy}
      >
        <Space orientation="vertical" style={{ width: "100%" }}>
          {error && <Alert type="error" title={error} />}
          <Input
            aria-label="Username"
            autoComplete="username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
          <Input.Password
            aria-label="Password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            onPressEnter={login}
          />
          <Input.Password
            aria-label="Invitation token"
            autoComplete="off"
            placeholder="One-use invitation token (new members only)"
            value={invitation}
            onChange={(e) => setInvitation(e.target.value)}
          />
        </Space>
      </Modal>
    </Space>
  );
}
