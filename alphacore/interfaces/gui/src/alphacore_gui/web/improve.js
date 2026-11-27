const get = (id) => document.getElementById(`improve-${id}`);
const form = get("select");
let history;
let pending;
let refreshRevision = 0;

class RequestError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function request(path, body) {
  const response = await fetch(
    `/api/v1/improvement${path}`,
    body
      ? {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Alpha-Request": "1",
          },
          body: JSON.stringify(body),
        }
      : undefined,
  );
  const data = await response.json();
  if (!response.ok) {
    throw new RequestError(
      response.status,
      data.error?.message ?? `HTTP ${response.status}`,
    );
  }
  if (data.api_version !== 1)
    throw new Error("Improve requires API version 1.");
  return data;
}

function renderHistory(current) {
  history = current;
  get("status").textContent =
    `${history.run.run_id} · Selected: ${history.current_version_id ?? "unavailable"}`;
  get("history").textContent = JSON.stringify(history, null, 2);
  const select = get("version");
  const draft = select.value;
  select.replaceChildren(
    ...history.versions.map(
      ({ version }) => new Option(version.version_id, version.version_id),
    ),
  );
  if (history.versions.some(({ version }) => version.version_id === draft))
    select.value = draft;
  form.hidden = !history.versions.length;
}

async function refresh({ hideOnError = false } = {}) {
  const revision = ++refreshRevision;
  get("error").textContent = "";
  try {
    const { history: current } = await request("");
    if (revision === refreshRevision) renderHistory(current);
  } catch (error) {
    if (revision !== refreshRevision) return;
    if (hideOnError) form.hidden = true;
    get("error").textContent = error.message;
  }
}

const showHistory = () => refresh({ hideOnError: true });
get("refresh").addEventListener("click", showHistory);
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = form.querySelector("button");
  if (button.disabled || !history) return;
  const version = get("version").value;
  const reason = get("reason").value.trim();
  const retry = pending?.version_id === version && pending.reason === reason;
  const prompt = retry
    ? `Retry the original selection of ${version}?`
    : `Record selection of ${version}?`;
  if (!version || !reason || !window.confirm(prompt)) return;
  if (!retry) {
    pending = {
      version_id: version,
      expected_version_id: history.current_version_id,
      reason,
      idempotency_key: crypto.randomUUID(),
    };
  }
  refreshRevision++;
  button.disabled = true;
  get("error").textContent = "";
  try {
    await request("/select", pending);
    pending = undefined;
    await refresh();
  } catch (error) {
    if (
      error instanceof RequestError &&
      error.status >= 400 &&
      error.status < 500
    ) {
      pending = undefined;
    }
    get("error").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
showHistory();
