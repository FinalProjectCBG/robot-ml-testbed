"use strict";

window.addEventListener("session-ready", () => {
  if (!profile.chat) return;
  const log = byId("chat-log");
  const form = byId("chat-form");
  const input = byId("chat-input");
  const send = byId("send-chat");
  const advanced = byId("advanced-setup");
  const badge = byId("chat-agent");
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

  let current = 0;
  async function submit(body, text) {
    const turn = ++current;
    line("user", text);
    send.disabled = true;
    send.textContent = "Sending…";
    try {
      const result = await api("workspace/chat", {conversation: profile.conversation, ...body});
      if (turn !== current) return;
      line("agent", result.reply);
      if (result.proposal) {
        window.dispatchEvent(new CustomEvent("workspace-preview", {detail: result.proposal}));
      } else if (!result.preserve) {
        window.dispatchEvent(new Event("workspace-reset"));
      }
      if (result.fallback) advanced.open = true;
    } catch (error) {
      if (turn !== current) return;
      window.dispatchEvent(new Event("workspace-reset"));
      line("agent", error.message);
    } finally {
      if (turn === current) {
        send.textContent = "Send";
        send.disabled = false;
        input.focus({preventScroll: true});
      }
    }
  }

  form.onsubmit = event => {
    event.preventDefault();
    const message = input.value.trim();
    if (!message || send.disabled) return;
    input.value = "";
    submit({message}, message);
  };
  window.addEventListener("workspace-upload", ({detail}) => {
    if (!advanced.open) submit({upload: detail.id}, "Uploaded " + detail.name);
  });
});
