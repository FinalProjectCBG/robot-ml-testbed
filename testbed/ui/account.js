"use strict";
const byId = id => document.getElementById(id);
const welcome = byId("detail").textContent;
let csrf = "";

function show(title, detail, action, profile) {
  byId("title").textContent = title;
  byId("detail").textContent = detail;
  byId("notice").textContent = "";
  byId("error").textContent = "";
  for (const id of ["sign-in", "choose", "signup", "check-status"]) {
    if (byId(id)) byId(id).hidden = id !== action;
  }
  byId("sign-out").hidden = byId("identity").hidden = !profile;
  byId("username").textContent = profile?.username || "";
  byId("email").textContent = profile?.email || "";
  csrf = profile?.csrf || "";
}

async function api(path, body) {
  const response = await fetch(path, body ? {
    method: "POST", headers: {"Content-Type": "application/json", "X-CSRF-Token": csrf},
    body: JSON.stringify(body)
  } : {});
  const data = await response.json();
  if (!response.ok && response.status !== 401) throw Error(data.error || "Try again later.");
  return response.ok ? data : null;
}

async function refresh() {
  const profile = await api("/api/account");
  if (!profile) {
    byId("choose")?.reset();
    byId("signup").reset();
    show("Sign in to the lab", welcome, "sign-in");
  } else if (profile.status === "applicant") {
    show("Request access", "Tell the lab admin why you need access to Workspace.", "signup", profile);
  } else if (profile.status === "pending") {
    show("Request pending", "A lab admin will review your request. Check back here for a decision before you enter Workspace.", "check-status", profile);
  }
}

async function perform(action) {
  byId("error").textContent = "";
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

byId("sign-in").onclick = () => {
  if (!byId("choose")) {
    location.assign("/auth/login");
    return;
  }
  show("Choose a profile", "Each profile simulates sign-in with a verified email and an authenticator app.", "choose");
  byId("demo-user").focus();
};
byId("choose")?.addEventListener("submit", event => {
  event.preventDefault();
  perform(async () => {
    await api("/api/demo-login", {username: byId("demo-user").value});
    await refresh();
  });
});
byId("signup").onsubmit = event => {
  event.preventDefault();
  perform(async () => {
    await api("/api/request-access", {reason: byId("reason").value});
    await refresh();
  });
};
byId("check-status").onclick = () => perform(async () => {
  await refresh();
  if (!byId("check-status").hidden) byId("notice").textContent = "Checked just now. Your request is still pending.";
});
byId("sign-out").onclick = () => perform(async () => {
  const result = await api("/api/end-session", {});
  if (result?.logout) location.replace(result.logout);
  else await refresh();
});
perform(refresh);
