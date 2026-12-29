"use strict";
const byId = id => document.getElementById(id);
const names = {
  bootstrap: "First admin appointed", recover: "Admin access recovered",
  approve: "Approved as User", reject: "Request rejected", reopen: "Request reopened",
  suspend: "Access suspended", reinstate: "Access reinstated",
  "email-change": "Verified email changed",
  "lock-authenticator": "Authenticator locked", "restore-authenticator": "Authenticator restored"
};
const titleCase = text => text[0].toUpperCase() + text.slice(1);
const when = seconds => new Date(seconds * 1000).toLocaleString();
const state = row => row.locked ? "Locked" : titleCase(row.status === "approved" ? row.role : row.status);
let csrf, records, selected;

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function selectAccount(row) {
  selected = row;
  byId("notice").textContent = byId("error").textContent = "";
  for (const button of byId("accounts").children) {
    button.setAttribute("aria-current", String(button.value === String(row.id)));
  }
  byId("name").textContent = row.username;
  byId("email").textContent = `${row.email} · Verified email · Account #${row.id}`;
  byId("state").textContent = state(row);
  byId("request").hidden = !row.requested_at;
  byId("requested").textContent = row.requested_at ? `Requested ${when(row.requested_at)}` : "";
  byId("reason").textContent = row.reason;
  byId("decision").reset();
  byId("locked").hidden = !row.locked;
  byId("decision").hidden = Boolean(row.locked) || row.status === "applicant";
  byId("pending").hidden = row.status !== "pending";
  byId("reopen").hidden = row.status !== "rejected";
  byId("permissions").hidden = row.status !== "approved";
  byId("suspension").hidden = row.status !== "suspended";
  if (row.status === "suspended") {
    byId("restore-role").textContent = `The next sign-in restores the ${titleCase(row.role)} role.`;
  }
  for (const option of byId("role").options) option.disabled = option.value === row.role;
  const history = byId("history");
  history.replaceChildren();
  for (const entry of records.history.filter(item => item.target === row.id)) {
    const action = entry.action === "role" ? `Role changed to ${titleCase(entry.role)}` : names[entry.action];
    const actor = entry.actor_id ? `${entry.actor} (#${entry.actor_id})` : "Operator";
    const line = element("li", "");
    line.append(element("strong", action), element("small", `${actor} · ${when(entry.decided_at)}`),
                element("p", entry.note));
    if (entry.explanation) line.append(element("p", `Shared with applicant · ${entry.explanation}`));
    history.append(line);
  }
  if (!history.children.length) history.append(element("li", "No decisions yet."));
  byId("review").hidden = false;
}

async function api(path, body) {
  const response = await fetch(path, body ? {
    method: "POST", headers: {"Content-Type": "application/json", "X-CSRF-Token": csrf},
    body: JSON.stringify(body)
  } : {});
  if (response.status === 401 || response.status === 403) location.replace("/");
  const data = await response.json();
  if (!response.ok) throw Error(data.error || "Refresh to check account access.");
  return data;
}

async function refresh() {
  records = await api("/api/admin/accounts");
  const pending = records.accounts.filter(row => row.status === "pending").length;
  byId("count").textContent = `${records.accounts.length} accounts · ${pending} pending`;
  byId("accounts").replaceChildren();
  for (const row of records.accounts) {
    const button = element("button", row.username);
    button.value = row.id;
    button.append(element("span", state(row)));
    button.onclick = () => selectAccount(row);
    byId("accounts").append(button);
  }
  selectAccount(records.accounts.find(row => row.id === selected?.id) || records.accounts[0]);
}

async function perform(action) {
  byId("error").textContent = byId("notice").textContent = "";
  const buttons = document.querySelectorAll("button");
  buttons.forEach(button => button.disabled = true);
  try {
    await action();
  } catch (error) {
    byId("error").textContent = error.message;
  } finally {
    buttons.forEach(button => button.disabled = false);
  }
}

byId("decision").onsubmit = event => {
  event.preventDefault();
  const action = event.submitter.id === "change-role" ? "role" : event.submitter.id;
  if (action === "role" && !byId("role").value) {
    byId("error").textContent = "Choose a different role.";
    return;
  }
  const data = {action, id: selected.id, version: selected.version, note: byId("note").value};
  if (action === "reject") data.explanation = byId("explanation").value;
  if (action === "role") data.role = byId("role").value;
  perform(async () => {
    await api("/api/admin/accounts", data);
    await refresh();
    byId("notice").textContent = action === "role" ? "Role changed." : names[action] + ".";
  });
};
byId("refresh").onclick = () => perform(refresh);
byId("sign-out").onclick = () => perform(async () => {
  const result = await api("/api/end-session", {});
  location.replace(result.logout || "/");
});
window.addEventListener("pageshow", event => {
  if (event.persisted) location.reload();
});
perform(async () => {
  csrf = (await api("/api/account")).csrf;
  watchSession(csrf);
  await refresh();
});
