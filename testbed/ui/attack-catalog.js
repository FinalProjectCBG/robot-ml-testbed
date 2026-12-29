"use strict";

window.addEventListener("session-ready", () => {
  if (profile.role !== "admin") return;
  const open = byId("open-catalog");
  const dialog = byId("attack-catalog");
  const search = byId("catalog-search");
  const count = byId("catalog-count");
  const manager = byId("type-manager");
  const edit = byId("type-edit");
  const rename = byId("type-rename");
  const typeFilter = byId("catalog-type");
  let selected;
  let types;
  let entries;
  let current;
  const results = byId("catalog-results");
  const filters = [
    [typeFilter, "attack_type"],
    [byId("catalog-model"), "model_type"], [byId("catalog-kind"), "kind"], [byId("catalog-hook"), "hook"],
    [byId("catalog-origin"), "origin"], [byId("catalog-level"), "test_levels"],
  ];

  const details = byId("catalog-details");

  edit.onchange = () => {
    rename.value = types[edit.value] || "";
    rename.disabled = byId("type-save").disabled = byId("type-delete").disabled = !edit.value;
  };

  function showTypes(labels, preferred) {
    types = labels;
    const filter = typeFilter.value;
    typeFilter.options.length = 1;
    edit.replaceChildren();
    for (const [id, label] of Object.entries(types)) {
      typeFilter.add(new Option(label, id));
      edit.add(new Option(label + " · " + id, id));
    }
    if (Object.hasOwn(types, filter)) typeFilter.value = filter;
    if (Object.hasOwn(types, preferred)) edit.value = preferred;
    edit.onchange();
  }

  async function changeType(action) {
    const request = current;
    const id = action === "create" ? byId("type-id").value.trim() : edit.value;
    const name = action === "create" ? byId("type-name").value.trim() : rename.value.trim();
    const body = action === "delete" ? {action, id} : {action, id, name};
    manager.inert = true;
    feedback("Saving…", false, "type-note");
    try {
      const labels = await api("admin/attack-types", body);
      if (current !== request) return;
      const message = {create: "Created " + name, rename: "Renamed to " + name, delete: "Deleted " + types[id]};
      if (action === "create") byId("type-id").value = byId("type-name").value = "";
      showTypes(labels, id);
      render(selected);
      feedback(message[action] + ".", false, "type-note");
    } catch (error) {
      if (current === request) feedback(error.message, true, "type-note");
    } finally {
      if (current === request) manager.inert = false;
    }
  }

  byId("type-create").onclick = () => changeType("create");
  byId("type-save").onclick = () => changeType("rename");
  byId("type-delete").onclick = () => changeType("delete");

  function element(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  }

  function membership(entry) {
    const group = document.createElement("fieldset");
    group.className = "catalog-membership";
    const options = document.createElement("div");
    for (const [id, name] of Object.entries(types)) {
      const box = document.createElement("input");
      box.type = "checkbox";
      box.value = id;
      box.defaultChecked = entry.attack_type.includes(id);
      const label = document.createElement("label");
      label.append(box, name);
      options.append(label);
    }
    const save = element("button", "Save membership");
    save.disabled = true;
    const boxes = [...options.querySelectorAll("input")];
    options.onchange = () => {
      save.disabled = boxes.every(box => box.checked === box.defaultChecked);
    };
    save.onclick = async () => {
      const request = current;
      const {model_type, name, digest} = entry;
      const attack_type = boxes.filter(box => box.checked).map(box => box.value);
      group.disabled = true;
      feedback("Saving…", false, "type-note");
      try {
        await api("admin/attacks/assign", {model_type, name, digest, attack_type});
        if (current !== request) return;
        entry.attack_type = attack_type;
        if (save.isConnected) render(entry);
        feedback((attack_type.length ? "Saved membership for " : "Ungrouped ") + name + ".", false, "type-note");
      } catch (error) {
        group.disabled = false;
        if (current === request) feedback(error.message, true, "type-note");
      }
    };
    const actions = document.createElement("footer");
    actions.append(save, element("span", "Clear all and save to ungroup this revision."));
    group.append(element("legend", "Attack types · revision " + entry.digest.slice(0, 12)), options, actions);
    return group;
  }

  function select(button, entry) {
    selected = entry;
    for (const item of results.children) {
      item.setAttribute("aria-pressed", item === button);
      item.tabIndex = item === button ? 0 : -1;
    }
    const v = entry.vulnerability;
    const top = document.createElement("div");
    top.className = "actions";
    const download = element("button", "Download ZIP");
    const status = document.createElement("p");
    status.setAttribute("role", "status");
    download.onclick = async () => {
      download.disabled = true;
      status.textContent = "Preparing package…";
      const {model_type, name, digest} = entry;
      try {
        const blob = await api("admin/attacks/download", {model_type, name, digest});
        if (!download.isConnected || !dialog.open) return;
        const link = document.createElement("a");
        link.download = model_type + "-" + name + ".zip";
        link.href = URL.createObjectURL(blob);
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
        status.textContent = "Download started for " + link.download;
      } catch (error) {
        status.className = "catalog-requirement";
        status.textContent = error.status ? error.message : "Download failed. Please try again.";
      } finally {
        download.disabled = false;
      }
    };
    top.append(element("h4", entry.name), download);
    details.replaceChildren(top, status, element("p", entry.description));
    if (entry.requirements.length) {
      const message = element("p", entry.requirements.join(" "));
      message.className = "catalog-requirement";
      details.append(message);
    }

    if (entry.kind === "attack" && v.planner_request?.role !== "allowed") details.append(membership(entry));
    const facts = document.createElement("dl");
    const rows = [
      ["Model type", entry.model_type], ["Kind", entry.kind + " · " + entry.origin],
      ["Hook", [entry.hook, entry.channel].filter(Boolean).join(" · ")],
      ["Method", v.test_plugins[0]?.method], ["Test levels", entry.test_levels.join(", ")],
      ["Capabilities", entry.required_capabilities.join(", ")], ["Failure", v.failure],
      ["Source", entry.source], ["References", v.sources.join(", ")],
    ];
    for (const [label, value] of rows) {
      if (typeof value === "string" && value && !(label === "References" && value === entry.source)) {
        facts.append(element("dt", label), element("dd", value));
      }
    }
    const settings = document.createElement("details");
    settings.id = "catalog-settings";
    settings.append(element("summary", "Settings"), element("pre", entry.settings_json));
    details.append(facts, settings);
    details.scrollTop = 0;
  }

  results.onkeydown = event => {
    const target = {ArrowUp: event.target.previousElementSibling, ArrowDown: event.target.nextElementSibling,
      Home: results.firstElementChild, End: results.lastElementChild}[event.key];
    if (target instanceof HTMLButtonElement) {
      event.preventDefault();
      target.focus();
      target.click();
    }
  };

  function render(preferred) {
    if (!entries) return;
    const term = search.value.trim().toLowerCase();
    const matches = entries.filter(entry =>
      [entry.name, entry.description].some(text => text.toLowerCase().includes(term)) &&
      filters.every(([control, key]) => !control.value || [entry[key]].flat().includes(control.value)));
    count.textContent = matches.length === entries.length ? entries.length + " scenarios" :
      matches.length ? matches.length + " of " + entries.length + " scenarios" : "No matching scenarios.";
    results.parentElement.hidden = !matches.length;
    results.replaceChildren();
    details.replaceChildren();
    for (const entry of matches) {
      const button = document.createElement("button");
      const title = document.createElement("strong");
      title.textContent = entry.name;
      const subtitle = document.createElement("span");
      subtitle.textContent = [entry.model_type, entry.kind, entry.origin].join(" · ");
      button.append(title, subtitle);
      button.onclick = () => select(button, entry);
      results.append(button);
    }
    if (matches.length) {
      const index = Math.max(0, matches.indexOf(preferred));
      select(results.children[index], matches[index]);
      results.scrollTop = index ? results.children[index].offsetTop - results.firstElementChild.offsetTop : 0;
    }
  }

  function reset() {
    search.value = "";
    for (const [control] of filters) control.value = "";
  }

  search.oninput = render;
  for (const [control] of filters) control.onchange = render;
  byId("clear-catalog").onclick = () => {
    reset();
    render();
    search.focus();
  };

  open.hidden = false;
  open.onclick = async () => {
    const request = current = Promise.all([api("admin/attacks"), api("attack-types")]);
    count.textContent = "Loading scenarios…";
    dialog.showModal();
    try {
      const [data, labels] = await request;
      if (request !== current) return;
      showTypes(labels);
      manager.hidden = false;
      entries = data;
      for (const [control, key] of filters) {
        if (key === "attack_type") continue;
        const options = new Set(entries.flatMap(entry => entry[key]));
        for (const value of [...options].sort()) control.add(new Option(value, value));
      }
      render();
    } catch {
      if (request === current) count.textContent = "Could not load the catalog. Close and reopen to retry.";
    }
  };
  function clearCatalog() {
    if (dialog.open) return;
    current = null;
    manager.inert = manager.open = false;
    manager.hidden = true;
    selected = null;
    edit.replaceChildren();
    for (const input of manager.querySelectorAll("input")) input.value = "";
    types = null;
    byId("type-note").textContent = "";
    entries = null;
    reset();
    for (const [control] of filters) control.options.length = 1;
    results.parentElement.hidden = true;
    results.replaceChildren();
    details.replaceChildren();
    count.textContent = "";
  }
  byId("close-catalog").onclick = () => {
    dialog.close();
    clearCatalog();
  };
  dialog.onclose = clearCatalog;
});
