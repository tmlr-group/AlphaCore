export type Principal = {
  subject: string;
  label: string;
  workspace_id: string;
  role: string;
  scopes: string[];
  profile: string;
};
export type Workspace = { id: string; name: string; role: string };
export type Revision<T = Record<string, unknown>> = {
  id: string;
  version: number;
  sha256: string;
  content: T;
};
export type Capability = {
  version: number;
  assistant_read_tools?: string[];
  workspace: Principal;
  operations: {
    name: string;
    scope: string;
    permitted: boolean;
    input_schema: unknown;
  }[];
};

export function credentials(): Record<string, string> {
  const token = sessionStorage.getItem("diana.auth.token");
  const workspace = sessionStorage.getItem("diana.auth.workspace");
  return {
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(workspace ? { "X-Workspace-Id": workspace } : {}),
  };
}

export async function workspaceJson<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { ...credentials(), ...(init?.headers ?? {}) },
  });
  const body = await response.json();
  if (!response.ok)
    throw new Error(
      typeof body.detail === "string"
        ? body.detail
        : `Workspace request failed (${response.status})`,
    );
  return body;
}

export function operation<T>(
  name: string,
  args: object = {},
  signal?: AbortSignal,
): Promise<T> {
  return workspaceJson(`/api/research/operations/${encodeURIComponent(name)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(args),
    signal,
  });
}

export async function mutation<T>(name: string, args: object): Promise<T> {
  const key = JSON.stringify([
    sessionStorage.getItem("diana.auth.workspace") ?? "local",
    name,
    args,
  ]);
  const bytes = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(key),
  );
  const digest = Array.from(new Uint8Array(bytes), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
  const records = JSON.parse(
    localStorage.getItem("diana.workspace.receipts") ?? "{}",
  ) as Record<string, string>;
  const request_id = records[digest] ?? crypto.randomUUID();
  records[digest] = request_id;
  localStorage.setItem("diana.workspace.receipts", JSON.stringify(records));
  return operation(name, { ...args, request_id });
}

export function downloadJson(name: string, value: unknown) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}
