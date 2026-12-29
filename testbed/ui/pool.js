"use strict";
const byId = id => document.getElementById(id);
const pool = "/api/admin/pool";
let csrf, issuedTo, expiry, pending = Promise.resolve();
const cards = new Map();

function hideCode() {
  clearTimeout(expiry);
  issuedTo = "";
  byId("code")?.remove();
  byId("ticket").hidden = true;
}

async function api(path, body) {
  const request = body ? {
    method: "POST", headers: {"Content-Type": "application/json", "X-CSRF-Token": csrf},
    body: JSON.stringify(body)
  } : {};
  const response = await fetch(path, request);
  if (response.status === 401 || response.status === 403) {
    hideCode();
    location.replace("/");
  }
  const data = await response.json();
  if (!response.ok) throw Error(data.error || "Refresh to check access.");
  return data;
}

function perform(action) {
  pending = pending.then(async () => {
    byId("error").textContent = "";
    await action();
  }).catch(error => byId("error").textContent = error.message);
}

function createCard(worker) {
  const card = byId("worker").content.firstElementChild.cloneNode(true);
  const form = card.querySelector("form");
  card.querySelector("h3").textContent = worker.name;
  form.oninput = () => form.dataset.editing = "true";
  form.onsubmit = event => {
    event.preventDefault();
    const limits = {};
    for (const [key, value] of new FormData(form)) limits[key] = value === "" ? null : Number(value);
    perform(async () => {
      await api(pool, {action: "limits", id: worker.id, limits});
      delete form.dataset.editing;
      await refresh();
      byId("notice").textContent = "Saved limits for " + worker.name + ".";
    });
  };
  const prompts = {
    revoke: "Revoke this worker permanently? Active jobs will be interrupted. Inspect the machine before confirming cleanup.",
    clean: "Have you stopped all work and removed temporary job files on this machine?",
    remove: "Remove this machine? It will need a new code to enroll again."
  };
  for (const button of card.querySelectorAll(".actions button")) {
    const action = button.value;
    button.onclick = () => {
      if (prompts[action] && !confirm(worker.name + " — " + prompts[action])) return;
      perform(async () => {
        await api(pool, {id: worker.id, action});
        byId("notice").textContent = "";
        await refresh();
      });
    };
  }
  byId("workers").append(card);
  cards.set(worker.id, card);
  return card;
}

function render(worker) {
  const card = cards.get(worker.id) || createCard(worker);
  const {report, mode, health, limits, cleanup_required: cleanup} = worker;
  const revoked = mode === "revoked", draining = mode === "draining";
  const badge = card.querySelector(".outcome");
  badge.textContent = revoked ? "revoked" : mode + " · " + health;
  badge.className = "outcome " + (worker.ready ? "o-pass" : revoked || health === "failed" ? "o-fail" : "o-unsafe");
  const busy = report?.busy ?? 0;
  card.querySelector(".utilization").textContent = busy + " of " + limits.executors + " executors in use";
  const meter = card.querySelector("progress");
  meter.max = limits.executors;
  meter.value = busy;
  const warning = card.querySelector(".warning");
  warning.textContent = cleanup ? "Waiting for cleanup confirmation."
    : health === "failed" ? "Checks failed. This machine cannot run jobs."
    : health === "pending" ? "Waiting for the first check-in." : "";
  const facts = card.querySelector("dl");
  facts.replaceChildren();
  function fact(label, value) {
    const dt = document.createElement("dt"), dd = document.createElement("dd");
    dt.textContent = label;
    dd.textContent = value;
    facts.append(dt, dd);
  }
  if (report) {
    fact("Last check-in", worker.age == null ? "Before restart" : Math.floor(worker.age) + " seconds ago");
    fact("CPU · RAM", report.cpu + " cores · " + report.ram_mib + " MiB");
    fact("GPU memory", report.gpu_mib.map(value => value + " MiB").join(", ") || "No GPUs");
    fact("Adapters", report.adapters.join(", ") || "None");
    fact("Simulators", report.simulators.join(", ") || "None");
    fact("Isolation", report.isolation ? "Passed" : "Failed");
    fact("Offline self-test", report.offline ? "Passed" : "Failed");
  }
  const form = card.querySelector("form");
  form.hidden = revoked;
  if (!form.dataset.editing) {
    for (const input of form.querySelectorAll("input")) {
      input.value = limits[input.name] ?? "";
      const total = input.name === "gpus" ? report?.gpu_mib.length : report?.[input.name];
      input.placeholder = total == null ? "" : String(total);
    }
  }
  card.querySelector(".controls-help").textContent = revoked
    ? "Verify all work has stopped and temporary files are gone before confirming cleanup."
    : "Pause to stop new jobs. Drain before removal. Revoke immediately interrupts work.";
  for (const button of card.querySelectorAll(".actions button")) {
    button.hidden = !({
      pause: mode === "active", resume: !revoked && mode !== "active", drain: !revoked && !draining,
      remove: draining || revoked, revoke: !revoked, clean: revoked && cleanup
    })[button.value];
    button.disabled = button.value === "remove" && !worker.removable;
  }
}

async function refresh() {
  const workers = await api(pool);
  for (const [id, card] of cards) {
    if (!workers.some(worker => worker.id === id)) {
      cards.delete(id);
      card.remove();
    }
  }
  byId("count").textContent = workers.length
    ? workers.filter(worker => worker.ready).length + " ready · " + workers.length + " enrolled"
    : "No machines enrolled.";
  for (const worker of workers) {
    if (worker.name === issuedTo) hideCode();
    render(worker);
  }
}

byId("enroll").onsubmit = event => {
  event.preventDefault();
  perform(async () => {
    const name = byId("machine-name").value.trim();
    const ticket = await api(pool, {action: "issue", name});
    hideCode();
    issuedTo = name;
    const code = document.createElement("input");
    code.id = "code";
    code.readOnly = true;
    code.autocomplete = "off";
    code.spellcheck = false;
    code.value = ticket.code;
    byId("instructions").before(code);
    byId("instructions").textContent = "Give this code only to the trusted worker on " + name +
      ". It works once for 10 minutes. Run the worker client and paste the code at its prompt.";
    byId("ticket").hidden = false;
    byId("code").select();
    expiry = setTimeout(hideCode, ticket.expires_in * 1000);
  });
};
byId("hide").onclick = hideCode;
byId("refresh").onclick = () => perform(refresh);
byId("sign-out").onclick = () => perform(async () => {
  hideCode();
  const result = await api("/api/end-session", {});
  location.replace(result.logout || "/");
});
window.addEventListener("pagehide", hideCode);
perform(async () => {
  csrf = (await api("/api/account")).csrf;
  watchSession(csrf);
  await refresh();
  setInterval(() => { if (!document.hidden) perform(refresh); }, 10000);
});
