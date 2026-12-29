"use strict";

window.addEventListener("session-ready", () => {
  if (profile.role !== "admin") return;
  const open = byId("open-catalog");
  const dialog = byId("attack-catalog");
  const search = byId("catalog-search");
  const count = byId("catalog-count");
  let entries;
  let current;
  const results = byId("catalog-results");
  const filters = [
    [byId("catalog-model"), "model_type"], [byId("catalog-kind"), "kind"], [byId("catalog-hook"), "hook"],
    [byId("catalog-origin"), "origin"], [byId("catalog-level"), "test_levels"],
  ];

  const details = byId("catalog-details");

  function element(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  }

  function select(button, entry) {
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

  function render() {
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
    if (matches.length) select(results.firstElementChild, matches[0]);
    results.scrollTop = 0;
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
    const request = current = api("admin/attacks");
    count.textContent = "Loading scenarios…";
    dialog.showModal();
    try {
      const data = await request;
      if (request !== current) return;
      entries = data;
      for (const [control, key] of filters) {
        const options = new Set(entries.flatMap(entry => entry[key]));
        for (const value of [...options].sort()) control.add(new Option(value, value));
      }
      render();
    } catch {
      if (request === current) count.textContent = "Could not load the catalog. Close and reopen to retry.";
    }
  };
  byId("close-catalog").onclick = () => dialog.close();
  dialog.onclose = () => {
    current = null;
    entries = null;
    reset();
    for (const [control] of filters) control.options.length = 1;
    results.parentElement.hidden = true;
    results.replaceChildren();
    details.replaceChildren();
    count.textContent = "";
  };
});
