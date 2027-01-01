"use strict";

window.addEventListener("session-ready", () => {
  const log = byId("chat-log");
  const form = byId("chat-form");
  const input = byId("chat-input");
  const send = byId("send-chat");
  const stop = byId("stop-chat");
  const approve = byId("approve-test");
  const advanced = byId("advanced-setup");
  const badge = byId("chat-agent");
  let current = 0;
  window.addEventListener("conversation-opened", ({detail}) => {
    current++;
    send.disabled = send.hidden = false;
    stop.hidden = true;
    log.replaceChildren();
    for (const message of detail.messages) {
      line(message.role === "user" ? "user" : "agent", message.content);
    }
  });

  if (!profile.chat) return;
  if (accountSite) log.querySelector("p").textContent =
    "Describe your test in your own words. Give a model name, paste a public link or upload a control policy.";
  badge.textContent = profile.chat;
  badge.classList.toggle("scripted", profile.chat === "Scripted demo");
  byId("chat-unavailable").hidden = true;
  byId("workspace-chat").hidden = badge.hidden = advanced.open = false;
  form.onchange = event => event.stopPropagation();

  function line(role, text) {
    const item = document.createElement("div");
    item.className = "msg " + role;
    item.textContent = text;
    log.append(item);
    log.scrollTop = log.scrollHeight;
  }

  async function submit(body, text) {
    const turn = ++current;
    // Wait for validation before echoing a link that could contain credentials.
    const checkLink = accountSite && body.message?.includes("://");
    if (text && !checkLink) line("user", text);
    input.placeholder = "Reply or change the test…";
    send.disabled = send.hidden = approve.disabled = true;
    stop.hidden = false;
    stop.disabled = !!body.cancel;
    try {
      const result = await api("workspace/chat", {conversation: profile.conversation, ...body});
      if (turn !== current) return;
      if (checkLink) line("user", text);
      line("agent", result.reply);
      if (!body.cancel && !result.preserve && (accountSite || !result.fallback)) {
        if (accountSite) window.dispatchEvent(new CustomEvent("workspace-links", {detail: result}));
        window.dispatchEvent(new CustomEvent("workspace-draft", {detail: result.draft}));
      }
      if (result.proposal) {
        window.dispatchEvent(new CustomEvent("workspace-preview", {detail: result.proposal}));
      } else if (!result.preserve) {
        window.dispatchEvent(new Event("workspace-reset"));
      }
      if (result.fallback) advanced.open = true;
    } catch (error) {
      if (turn !== current) return;
      if (!error.preserve) window.dispatchEvent(new Event("workspace-reset"));
      line("agent", error.message);
    } finally {
      if (turn === current) {
        send.disabled = send.hidden = false;
        stop.hidden = true;
        approve.disabled = !byId("cancel-test").hidden || (accountSite && !byId("approval-note").hidden);
        if (!body.cancel) input.focus({preventScroll: true});
      }
    }
  }

  function cancelReply() {
    if (!stop.hidden && !stop.disabled) submit({cancel: true});
  }
  stop.onclick = cancelReply;
  advanced.addEventListener("input", cancelReply);
  byId("cancel-proposal").addEventListener("click", cancelReply);
  form.onsubmit = event => {
    event.preventDefault();
    const message = input.value.trim();
    if (!message || send.disabled) return;
    input.value = "";
    const run = accountSite && byId("run-history")?.value;
    submit(run ? {message, run} : {message}, message);
  };
  window.addEventListener("workspace-upload", ({detail}) => {
    if (!advanced.open) submit({upload: detail.id}, (detail.manifest ? "Selected " : "Uploaded ") + detail.name);
  });
});
