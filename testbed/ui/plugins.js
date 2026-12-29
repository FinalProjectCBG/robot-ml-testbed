"use strict";

const byId = id => document.getElementById(id);
const changes = new BroadcastChannel("testbed-session");
let profile;
let blockedPairs = [];

function feedback(message, error = false, target = "run-note") {
  byId(target).classList.toggle("error", error);
  byId(target).textContent = message;
}

function ended() {
  sessionStorage.setItem("testbed-ended", "yes");
  location.reload();
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-CSRF-Token": profile?.csrf || ""},
    body: JSON.stringify(body),
  };
  const response = await fetch("/api/" + path, options);
  if (response.ok && response.headers.get("Content-Type") === "application/zip") return response.blob();
  const result = await response.json();
  if (response.status === 401) ended();
  if (!response.ok) throw Object.assign(new Error(result.error), {status: response.status});
  return result;
}

async function start() {
  try {
    profile = await api("session", {});
    feedback("", false, "session-note");
    sessionStorage.removeItem("testbed-ended");
    byId("ended").hidden = true;
    byId("workspace").hidden = byId("session").hidden = false;
    byId("role").textContent = profile.role[0].toUpperCase() + profile.role.slice(1);
    window.dispatchEvent(new Event("session-ready"));
  } catch (error) { feedback(error.message, true, "session-note"); }
}

byId("new-run").onclick = async () => {
  try {
    await api("new-run", {});
    location.reload();
  } catch (error) { feedback(error.message, true, "session-note"); }
};
byId("end-session").onclick = async () => {
  try {
    await api("end-session", {});
    changes.postMessage("ended");
    ended();
  } catch (error) { feedback(error.message, true, "session-note"); }
};
byId("start").onclick = start;
changes.onmessage = ended;
window.onpageshow = event => { if (event.persisted) location.reload(); };
if (sessionStorage.getItem("testbed-ended")) byId("ended").hidden = false;
else start();


function selectedNames(field) {
  const extra = byId("extra-" + field + "s").querySelectorAll("input:checked");
  return [byId(field).value, ...Array.from(extra, item => item.value)];
}
