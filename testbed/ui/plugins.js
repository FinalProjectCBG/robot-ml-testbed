"use strict";

const byId = id => document.getElementById(id);
const changes = new BroadcastChannel("testbed-session");
const accountSite = document.body.hasAttribute("data-account");
let profile;
const workspaceTab = accountSite && location.pathname === "/workspace"
  ? history.state?.workspaceTab || crypto.randomUUID().replaceAll("-", "") : null;
if (workspaceTab) history.replaceState({workspaceTab}, "");
let blockedPairs = [];

function feedback(message, error = false, target = "run-note") {
  byId(target).classList.toggle("error", error);
  byId(target).textContent = message;
}

function ended() {
  if (accountSite) return location.replace("/");
  sessionStorage.setItem("testbed-ended", "yes");
  location.reload();
}

function api(path, body) {
  if (window.workspaceHistory && ["propose", "campaign", "rerun", "model-links"].includes(path)) {
    return window.workspaceHistory.edit(() => request(path, body));
  }
  return request(path, body);
}

async function request(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-CSRF-Token": profile?.csrf || ""},
    body: JSON.stringify(body),
  };
  if (workspaceTab) options.headers = {...options.headers, "X-Workspace-Tab": workspaceTab};
  if (accountSite && profile) {
    options.headers = {...options.headers, "X-CSRF-Token": profile.csrf, ...window.workspaceHistory?.headers()};
  }
  const response = await fetch("/api/" + path, options);
  if (response.ok && response.headers.get("Content-Type") === "application/zip") return response.blob();
  const result = await response.json();
  if (response.status === 401) ended();
  if (!response.ok) throw Object.assign(new Error(result.error), {status: response.status, preserve: result.preserve});
  window.workspaceHistory?.saved(response);
  return result;
}

async function start() {
  try {
    profile = await api("session", accountSite ? undefined : {});
    if (accountSite) {
      watchSession(profile.csrf);
      byId("account").hidden = false;
      byId("demo").hidden = !profile.offline_demo;
      byId("end-session").textContent = "Sign out";
      byId("chat-unavailable").hidden = !!profile.chat;
      byId("chat-unavailable").textContent =
        "Planning chat is unavailable. Choose a model here and continue in Advanced setup.";
      byId("worker-note").textContent = "You can upload models and review test settings. Running a test requires an isolated worker.";
      byId("approval-note").textContent = profile.worker_block;
      byId("worker-note").hidden = byId("approval-note").hidden = false;
      byId("approve-test").disabled = true;
      if (byId("plugin-help")) byId("plugin-help").textContent = "Review package contents here. An isolated worker is required to test or enable code.";
    }
    feedback("", false, "session-note");
    sessionStorage.removeItem("testbed-ended");
    byId("ended").hidden = true;
    byId("workspace").hidden = byId("session").hidden = false;
    byId("role").textContent = profile.role[0].toUpperCase() + profile.role.slice(1);
    window.dispatchEvent(new Event("session-ready"));
  } catch (error) { feedback(error.message, true, "session-note"); }
}

byId("new-run").onclick = async () => {
  byId("workspace-chat").hidden = true;
  try {
    await api("new-run", {});
    location.reload();
  } catch (error) {
    byId("workspace-chat").hidden = !accountSite && !profile.chat;
    feedback(error.message, true, "session-note");
  }
};
byId("end-session").onclick = async () => {
  try {
    const result = await api("end-session", {});
    changes.postMessage("ended");
    if (result.logout) location.replace(result.logout);
    else ended();
  } catch (error) { feedback(error.message, true, "session-note"); }
};
byId("start").onclick = start;
changes.onmessage = ended;
window.onpageshow = event => { if (event.persisted) location.reload(); };
if (!accountSite && sessionStorage.getItem("testbed-ended")) byId("ended").hidden = false;
else start();


function taskSettings() {
  const tasks = selectedNames("task");
  if (!byId("one-run-task").checked) return {tasks};
  const instruction = byId("one-run-instruction").value.trim();
  const goal = Array.from(byId("joint-goals").querySelectorAll("input"), input => input.valueAsNumber);
  const tolerance = byId("joint-tolerance").valueAsNumber;
  if (!instruction || !goal.length || !goal.every(Number.isFinite) || !(tolerance > 0)) return null;
  const success = {kind: "joint-goal", goal, tolerance};
  return {one_run_task: {instruction, success}, tasks: tasks.length > 1 ? tasks.slice(1) : undefined};
}

function selectedNames(field) {
  const extra = byId("extra-" + field + "s").querySelectorAll("input:checked");
  return [byId(field).value, ...Array.from(extra, item => item.value)];
}

function scenarioSettings() {
  if (byId("all-attacks").checked) return {attacks: byId("scenario-scope").value};
  const attacks = selectedNames("attack").filter(Boolean);
  const groups = Array.from(byId("attack-types").querySelectorAll("input:checked"), item => item.value);
  if (!groups.length) return {attacks};
  return {attacks: attacks.length ? attacks : undefined, attack_types: groups};
}

function selectedReferences() {
  const references = {};
  for (const select of document.querySelectorAll("#reference, #extra-references select")) {
    if (select.value) references[select.dataset.model] = select.value;
  }
  return references;
}

function campaignSettings() {
  const models = selectedNames("model");
  const selection = {models, simulator: byId("simulator").value, environments: selectedNames("environment"),
    ...taskSettings(), ...scenarioSettings()};
  const references = selectedReferences();
  if (Object.keys(references).length) selection.references = references;
  if (byId("pair-tasks").checked) {
    selection.pairings = Array.from(byId("pairings").querySelectorAll("input:checked"),
      box => ({model: box.dataset.model, task: box.value}));
  }
  return selection;
}
