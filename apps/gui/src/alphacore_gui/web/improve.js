const get = (id) => document.getElementById(`improve-${id}`);
const form = get("select");
let history;
let pending;

async function request(path, body) {
  const response = await fetch(`/api/v1/improvement${path}`, body ? {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Alpha-Request": "1" },
    body: JSON.stringify(body),
  } : undefined);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error?.message ?? `HTTP ${response.status}`);
  if (data.api_version !== 1) throw new Error("Improve requires API version 1.");
  return data;
}

async function refresh() {
  const { history: current } = await request("");
  history = current;
  get("status").textContent = `${history.run.run_id} · Selected: ${history.current_version_id ?? "unavailable"}`;
  get("history").textContent = JSON.stringify(history, null, 2);
  get("version").replaceChildren(...history.versions.map(({ version }) =>
    new Option(version.version_id, version.version_id)));
  form.hidden = !history.versions.length;
}

async function showHistory() {
  get("error").textContent = "";
  try {
    await refresh();
  } catch (error) {
    form.hidden = true;
    get("error").textContent = error.message;
  }
}

get("refresh").addEventListener("click", showHistory);
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = form.querySelector("button");
  if (button.disabled || !history) return;
  const fields = {
    version_id: get("version").value,
    expected_version_id: history.current_version_id,
    reason: get("reason").value.trim(),
  };
  if (!fields.reason || !window.confirm(`Record selection of ${fields.version_id}?`)) return;
  const fingerprint = JSON.stringify(fields);
  if (pending?.fingerprint !== fingerprint) {
    pending = { fingerprint, key: crypto.randomUUID() };
  }
  button.disabled = true;
  get("error").textContent = "";
  try {
    await request("/select", { ...fields, idempotency_key: pending.key });
    pending = undefined;
    await refresh();
  } catch (error) {
    get("error").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
showHistory();
