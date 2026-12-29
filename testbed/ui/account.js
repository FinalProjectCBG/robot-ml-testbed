"use strict";
const byId = id => document.getElementById(id);
const welcome = byId("detail").textContent;
let csrf = "";

// Another tab can finish signing in after this one has already cleared its visit.
// Share only the notification. The server identifies the new visit on a fresh page.
const signIns = window.BroadcastChannel ? new BroadcastChannel("testbed-sign-in") : null;
signIns?.addEventListener("message", () => {
  if (!csrf) location.replace("/");
});

function show(title, detail, action, profile) {
  if (action !== "signup") byId("signup").reset();
  byId("title").textContent = title;
  byId("detail").textContent = detail;
  byId("notice").textContent = "";
  byId("error").textContent = "";
  for (const id of ["sign-in", "choose", "signup", "check-status"]) {
    if (byId(id)) byId(id).hidden = id !== action;
  }
  byId("sign-out").hidden = byId("identity").hidden = !profile;
  byId("account-actions").hidden = !profile?.role;
  byId("manage-pool").hidden = byId("manage-accounts").hidden = profile?.role !== "admin";
  byId("username").textContent = profile?.username || "";
  byId("email").textContent = profile?.email || "";
  if (profile && !csrf) signIns?.postMessage("signed-in");
  csrf = profile?.csrf || "";
  watchSession(csrf);
}

function resetVisit() {
  byId("choose")?.reset();
  show("Sign in to the lab", welcome, "sign-in");
}

async function api(path, body) {
  const response = await fetch(path, body ? {
    method: "POST", headers: {"Content-Type": "application/json", "X-CSRF-Token": csrf},
    body: JSON.stringify(body)
  } : {});
  const data = await response.json();
  if (response.status === 403 && csrf) {
    resetVisit();
    location.replace("/");
    throw Error("Your session has changed.");
  }
  if (!response.ok && response.status !== 401) throw Error(data.error || "Try again later.");
  return response.ok ? data : null;
}

async function refresh() {
  const profile = await api("/api/account");
  if (!profile) {
    resetVisit();
  } else if (csrf && profile.csrf !== csrf) {
    // A different tab signed in. Never bind this form to its new visit.
    resetVisit();
    location.replace("/");
  } else if (profile.status === "applicant") {
    show("Request access", "Tell the lab admin why you need access to Workspace.", "signup", profile);
  } else if (profile.status === "pending") {
    show("Request pending", "A lab admin will review your request. Check back here for a decision before you enter Workspace.", "check-status", profile);
  } else if (profile.status === "rejected") {
    show("Request rejected", profile.explanation, null, profile);
  } else if (profile.status === "suspended") {
    show("Access suspended", "A lab admin must reinstate your access. Sign in again after reinstatement.", null, profile);
  } else if (profile.status === "approved" && !profile.role) {
    const next = byId("choose")
      ? "Sign out, then choose the same demo profile to open Workspace."
      : "Sign out and sign in again with your authenticator app to use your new access.";
    show("Access approved", next, null, profile);
  } else if (profile.status === "approved") {
    const role = profile.role[0].toUpperCase() + profile.role.slice(1);
    show("Access approved", `You’re signed in as a lab ${role}.`, null, profile);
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
