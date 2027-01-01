"use strict";

window.addEventListener("session-ready", () => {
  const pane = byId("test-pane");
  const review = byId("test-review");
  review.prepend(byId("proposal-heading"));
  pane.append(review, byId("cancel-test"), byId("test-results"));
  byId("workspace").append(pane);

  if (profile.chat) {
    const welcome = byId("chat-welcome");
    byId("chat-log").prepend(welcome);
    welcome.hidden = false;
  }
  const tools = byId("setup-tools");
  const upload = byId("upload-model");
  upload.title = "Upload a NumPy control policy (.npz, up to 4 MiB)";
  upload.labels[0].prepend(byId("attach-icon"));
  tools.append(upload.parentElement, byId("model-options"), byId("advanced-setup"));
  byId("setup").append(tools);
  byId("worker-note").textContent = "Tests run on an isolated worker after your approval.";

  const sidebar = byId("conversations");
  const search = byId("search-chats");
  const list = byId("chat-list");
  const dialog = byId("edit-chat");
  const title = byId("chat-title");
  const confirm = byId("confirm-chat");
  let latest = 0;
  let selected;
  let lastStorage = 0;

  async function storage() {
    const request = ++lastStorage;
    const line = byId("history-storage");
    const percent = ({used, limit}) => Math.floor(100 * used / limit) + "%";
    try {
      const info = await api("conversations/storage");
      if (request !== lastStorage) return;
      const parts = ["History storage · " + percent(info) + " used"];
      if (info.installation) parts.push("Installation · " + percent(info.installation) + " used");
      if (info.installation_warning) parts.push("Installation storage is low.");
      if (info.warning || info.installation_warning) parts.push("Delete an unneeded conversation to free space.");
      line.classList.toggle("warning", info.warning || info.installation_warning);
      line.textContent = parts.join("\n");
      line.title = info.used.toLocaleString() + " of " + info.limit.toLocaleString() + " bytes, including reservations";
    } catch (error) { if (request === lastStorage) failure(error); }
  }

  function failure(error) {
    if (error.status === 403) return ended();
    feedback(error.message, true, "history-note");
  }

  async function refresh() {
    const request = ++latest;
    storage();
    const query = search.value.trim();
    try {
      const rows = await api("conversations?q=" + encodeURIComponent(query));
      if (request !== latest) return;
      const current = rows.find(item => item.id === profile.conversation);
      byId("chat-actions").hidden = !current;
      if (current) selected = current;
      list.replaceChildren(...rows.map(item => {
        const button = document.createElement("button");
        button.textContent = item.title;
        if (item === current) button.setAttribute("aria-current", "true");
        button.onclick = () => openChat(item);
        return button;
      }));
      feedback(rows.length ? "" : query ? "No matching conversations." : "No saved conversations yet.",
        false, "history-note");
    } catch (error) { if (request === latest) failure(error); }
  }

  async function openChat(item) {
    try {
      const saved = await api("conversations/" + item.id + "/open", {});
      window.dispatchEvent(new Event("workspace-reset"));
      profile.conversation = saved.id;
      profile.revision = saved.revision;
      byId("test-results").hidden = true;
      byId("comparison").replaceChildren();
      byId("model-answer").hidden = true;
      byId("chat-input").value = "";
      feedback("");
      window.dispatchEvent(new CustomEvent("conversation-opened", {detail: saved}));
      window.dispatchEvent(new CustomEvent("workspace-draft", {detail: saved.draft}));
      if (!saved.messages.length || !profile.chat) byId("advanced-setup").open = true;
      await refresh();
    } catch (error) { failure(error); }
  }

  function edit(removing) {
    const path = "conversations/" + profile.conversation;
    const revision = profile.revision;
    byId("edit-heading").textContent = removing ? "Delete conversation?" : "Rename conversation";
    byId("delete-warning").hidden = !removing;
    byId("delete-warning").textContent = "This permanently removes “" + selected.title + "” and its saved test history.";
    title.parentElement.hidden = title.disabled = removing;
    title.value = selected.title;
    confirm.classList.toggle("danger", removing);
    confirm.textContent = removing ? "Delete conversation" : "Save title";
    byId("keep-chat").textContent = removing ? "Keep conversation" : "Cancel";
    dialog.querySelector("form").onsubmit = async event => {
      event.preventDefault();
      dialog.close();
      try {
        if (removing) {
          await api(path + "/delete", {revision, confirm: true});
          return location.reload();
        }
        const result = await api(path + "/rename", {revision, title: title.value});
        profile.revision = result.revision;
        search.value = "";
        await refresh();
      } catch (error) { failure(error); }
    };
    dialog.showModal();
    if (!removing) title.select();
  }

  let writes = Promise.resolve();
  window.workspaceHistory = {
    storage,
    // An edit made while the previous review is returning needs its new revision.
    edit(operation) {
      const conversation = profile.conversation;
      const result = writes.then(() => {
        if (profile.conversation !== conversation) throw new Error("Reopen the conversation to edit it.");
        return operation();
      });
      writes = result.catch(() => {});
      return result;
    },
    headers: () => ({"X-Workspace-Tab": workspaceTab, "X-Conversation": profile.conversation, "X-Revision": profile.revision}),
    saved(response) {
      if (response.headers.get("X-Conversation") !== profile.conversation) return;
      profile.revision = Number(response.headers.get("X-Revision"));
      search.value = "";
      refresh();
    }
  };
  search.oninput = refresh;
  byId("reload-chats").onclick = refresh;
  byId("new-chat").onclick = () => byId("new-run").click();
  byId("keep-chat").onclick = () => dialog.close();
  byId("rename-chat").onclick = () => edit(false);
  byId("delete-chat").onclick = () => edit(true);
  window.addEventListener("models-ready", () => {
    sidebar.hidden = false;
    if (profile.revision && !profile.active_run && !profile.last_run) openChat({id: profile.conversation});
    else refresh();
  });
});
