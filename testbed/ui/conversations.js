"use strict";

function frameReplay() {
  const pane = byId("test-pane");
  const bounds = pane.getBoundingClientRect();
  for (const replay of pane.querySelectorAll("robot-replay")) {
    const viewport = replay.querySelector(".viewport").getBoundingClientRect();
    if (viewport.bottom > bounds.top && viewport.top < bounds.bottom) {
      replay.scrollIntoView({block: "start"});
      break;
    }
  }
}

function setupDivider(name, container, panel, direction) {
  const main = container.closest("main");
  const divider = byId(name + "-divider");
  const property = "--" + name + "-width";
  const key = "workspace" + property;
  const saved = sessionStorage.getItem(key);
  if (saved) container.style.setProperty(property, saved);
  const remember = () => sessionStorage.setItem(key, container.style.getPropertyValue(property));
  const minimum = Number(divider.ariaValueMin);
  const maximum = () => name === "history" ? Math.min(400, container.clientWidth - 784) : container.clientWidth - 376;
  function updateSize() {
    if (!divider.offsetWidth) return;
    divider.ariaValueNow = panel.offsetWidth;
    divider.ariaValueMax = maximum();
    divider.ariaValueText = panel.offsetWidth + " pixels";
  }
  function resize(width) {
    container.style.setProperty(property, Math.max(minimum, Math.min(maximum(), width)) + "px");
  }
  const observer = new ResizeObserver(updateSize);
  observer.observe(panel);
  observer.observe(container);
  divider.onkeydown = event => {
    const widths = {Home: minimum, End: maximum(),
      ArrowLeft: panel.offsetWidth - direction * 24, ArrowRight: panel.offsetWidth + direction * 24};
    if (!Object.hasOwn(widths, event.key)) return;
    event.preventDefault();
    resize(widths[event.key]);
    remember();
    updateSize();
    frameReplay();
  };
  let drag;
  divider.onpointerdown = event => {
    if (!event.isPrimary || event.button !== 0) return;
    drag = {x: event.clientX, width: panel.getBoundingClientRect().width,
      before: container.style.getPropertyValue(property), folded: main.classList.contains("results-only")};
    divider.setPointerCapture(event.pointerId);
  };
  divider.onpointermove = event => {
    if (!drag || !event.isPrimary) return;
    if (name === "results") {
      // The drag that reopens the layout restores the original widths.
      if (drag.folded) {
        if (event.clientX > innerWidth * .2) main.classList.remove("results-only");
        return;
      }
      const fold = event.clientX < innerWidth * .12;
      main.classList.toggle("results-only", fold);
      if (fold) {
        container.style.setProperty(property, drag.before);
        return;
      }
    }
    resize(drag.width + direction * (event.clientX - drag.x));
  };
  divider.onlostpointercapture = () => {
    remember();
    drag = null;
    frameReplay();
  };
}

function setupFullscreen(pane) {
  const button = byId("fullscreen-results");
  function display(expanded) {
    pane.classList.toggle("expanded", expanded);
    button.ariaLabel = button.title = expanded ? "Exit full screen" : "Full screen";
    frameReplay();
  }
  function exit() {
    if (document.fullscreenElement === pane) document.exitFullscreen();
    display(false);
  }
  button.onclick = () => {
    if (pane.classList.contains("expanded")) return exit();
    display(true);
    // The fixed, viewport-sized pane also works where browser full screen is unavailable.
    pane.requestFullscreen?.().catch(() => {});
  };
  document.addEventListener("fullscreenchange", () => display(document.fullscreenElement === pane));
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && pane.classList.contains("expanded")) exit();
  });
  return exit;
}

function setupPanels(pane) {
  const main = pane.closest("main");
  const title = byId("setup").querySelector(".actions");
  const historyButton = byId("toggle-history");
  const resultsButton = byId("toggle-results");
  title.prepend(historyButton);
  title.append(resultsButton);
  setupDivider("history", main, byId("conversations"), 1);
  setupDivider("results", byId("workspace"), pane, -1);

  const exitFullscreen = setupFullscreen(pane);
  const restore = () => {
    main.classList.remove("results-only");
    frameReplay();
  };
  byId("restore-panels").onclick = restore;
  const stacked = matchMedia("(max-width: 1024px)");
  stacked.addEventListener("change", restore);

  function toggle(button, name, className) {
    function label() {
      const open = !main.classList.contains(className);
      button.setAttribute("aria-expanded", open);
      button.ariaLabel = button.title = (open ? "Hide " : "Show ") + name;
    }
    button.onclick = () => {
      const hidden = main.classList.toggle(className);
      label();
      if (stacked.matches && !hidden) byId(button.getAttribute("aria-controls")).scrollIntoView({block: "nearest"});
    };
    label();
    return label;
  }

  toggle(historyButton, "history", "hide-history");
  historyButton.hidden = false;
  const updateResults = toggle(resultsButton, "test details", "hide-results");
  function checkContent() {
    const firstOpen = resultsButton.hidden;
    resultsButton.hidden = !pane.querySelector(":scope > :not([hidden], #panel-actions)");
    main.classList.toggle("has-results", !resultsButton.hidden);
    byId("proposal-heading").textContent = !byId("test-review").hidden ? "Review test"
      : !byId("test-results").hidden ? "Test results" : "Test details";
    if (firstOpen && !resultsButton.hidden && stacked.matches) pane.scrollIntoView({block: "nearest"});
    if (resultsButton.hidden) {
      if (pane.classList.contains("expanded")) exitFullscreen();
      restore();
      main.classList.remove("hide-results");
      updateResults();
    }
  }
  const observer = new MutationObserver(checkContent);
  for (const child of pane.children) observer.observe(child, {attributeFilter: ["hidden"]});
  checkContent();
}

function setupAttachments() {
  const selected = byId("model-attachments");
  const options = byId("model-options");
  const summary = options.querySelector("summary");
  const model = byId("model");
  function attachment(choice) {
    const card = document.createElement("div");
    card.title = choice.title;
    const tick = document.createElement("span");
    tick.setAttribute("aria-hidden", "true");
    tick.textContent = "✓";
    const name = document.createElement("strong");
    name.textContent = [choice.dataset.name, choice.dataset.checkpoint].filter(Boolean).join(" · ");
    const source = document.createElement("small");
    source.textContent = choice.dataset.source;
    card.append(tick, name, source);
    return card;
  }

  function render(ids) {
    const choices = [...model.options].filter(choice => choice.value && ids.includes(choice.value));
    selected.replaceChildren(...choices.map(attachment));
    selected.hidden = !choices.length;
    const icon = byId("attach-icon");
    summary.textContent = selected.hidden ? "Saved uploads & links" : "Attach model";
    summary.title = summary.textContent;
    (selected.hidden ? byId("upload-model").labels[0] : summary).prepend(icon);
    if (!selected.hidden) options.open = false;
  }

  model.addEventListener("change", () => render(selectedNames("model")));
  byId("extra-models").addEventListener("change", () => render(selectedNames("model")));
  window.addEventListener("workspace-draft", ({detail}) => render(detail.models || [detail.model]));
}

window.addEventListener("session-ready", () => {
  const pane = byId("test-pane");
  const review = byId("test-review");
  byId("panel-actions").insertBefore(byId("comparison-status"), byId("restore-panels"));
  pane.append(review, byId("cancel-test"), byId("test-results"));
  byId("workspace").append(byId("results-divider"), pane);
  setupPanels(pane);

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
  setupAttachments();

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

  let poll;
  async function refresh(passive = false) {
    clearTimeout(poll);
    const request = ++latest;
    if (!passive) storage();
    const query = search.value.trim();
    try {
      const rows = await api("conversations?q=" + encodeURIComponent(query));
      if (request !== latest) return;
      const current = rows.find(item => item.id === profile.conversation);
      byId("chat-actions").hidden = !current;
      if (current) selected = current;
      // A second signed-in device may approve work while this sidebar is open.
      const delay = rows.some(item => item.status) ? 1000 : 4000;
      poll = setTimeout(() => refresh(true), delay);
      const buttons = rows.map(item => {
        const button = document.createElement("button");
        button.dataset.conversation = item.id;
        button.textContent = item.title;
        if (item.status) {
          const progress = document.createElement("small");
          progress.textContent = item.status[0].toUpperCase() + item.status.slice(1);
          if (item.total) progress.textContent += " · " + item.completed + " of " + item.total;
          button.append(progress);
        }
        if (item === current) button.setAttribute("aria-current", "true");
        button.onclick = () => openChat(item);
        return button;
      });
      if (list.childElementCount !== buttons.length || buttons.some((button, i) => !button.isEqualNode(list.children[i]))) {
        list.replaceChildren(...buttons);
        if (passive) storage();
      }
      if (passive && byId("history-note").classList.contains("error")) return;
      feedback(rows.length ? "" : query ? "No matching conversations." : "No saved conversations yet.",
        false, "history-note");
    } catch (error) { if (request === latest) failure(error); }
  }

  async function openChat(item) {
    // Do not let the previous chat's approval or cancellation controls act
    // between selecting a new conversation and receiving its saved state.
    const workspace = byId("workspace");
    workspace.inert = sidebar.inert = true;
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
      // The restored conversation can accept input while its sidebar catches up.
      workspace.inert = false;
      await refresh();
    } catch (error) { failure(error); }
    finally { workspace.inert = sidebar.inert = false; }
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
    refresh, storage,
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
  search.oninput = () => refresh();
  byId("reload-chats").onclick = () => refresh();
  byId("new-chat").onclick = () => byId("new-run").click();
  byId("keep-chat").onclick = () => dialog.close();
  byId("rename-chat").onclick = () => edit(false);
  byId("delete-chat").onclick = () => edit(true);
  window.addEventListener("models-ready", () => {
    sidebar.hidden = false;
    if (profile.revision) openChat({id: profile.conversation});
    else refresh();
  });
});
