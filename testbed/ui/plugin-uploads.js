"use strict";

window.addEventListener("session-ready", () => {
  const model = byId("model");
  const simulator = byId("simulator");
  const environment = byId("environment");
  const attack = byId("attack");
  const reference = byId("reference");
  reference.onchange = () => refreshAttacks().catch(failure);
  const panel = byId("source-review");
  const enable = byId("enable-plugin");
  const dismiss = byId("dismiss-plugin");
  const uploads = [...document.querySelectorAll("#manage-plugins input[type=file]")];
  let digest, choices, reviewing, canTrial, activeTrial;

  function extraChoices(field, selected) {
    const container = byId("extra-" + field.id + "s");
    const keep = field === model || container.dataset.simulator === simulator.value
      ? [...container.querySelectorAll("input:checked")].map(box => box.value) : [];
    container.dataset.simulator = simulator.value;
    container.replaceChildren();
    for (const choice of field.options) {
      if (choice.selected || !choice.value) continue;
      const label = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.value = choice.value;
      box.checked = (selected || keep).includes(choice.value);
      label.append(box, choice.text);
      container.append(label);
    }
    container.parentElement.hidden = !container.childElementCount;
  }
  const groups = byId("attack-types");
  function scenarioChoices(catalog, draft) {
    const checked = draft
      ? new Map((draft.attack_types || []).map(id => [id, catalog.attack_types[id] || id]))
      : new Map([...groups.querySelectorAll("input:checked")].map(box => [box.value, box.dataset.name]));
    const counts = new Map();
    for (const match of catalog.matches || []) {
      for (const key of Object.keys(match.attack_types)) counts.set(key, (counts.get(key) || 0) + 1);
    }
    groups.replaceChildren();
    for (const [key, name] of new Map([...checked, ...Object.entries(catalog.attack_types || {})])) {
      if (!counts.has(key) && !checked.has(key)) continue;
      const label = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.value = key;
      box.dataset.name = name;
      box.checked = checked.has(key);
      label.append(box, name + (counts.has(key) ? " (" + counts.get(key) + ")" : " (unavailable)"));
      groups.append(label);
    }
    attack.replaceChildren();
    for (const kind of ["attack", "fault"]) {
      const options = document.createElement("optgroup");
      options.label = kind === "attack" ? "Attacks" : "Faults";
      for (const match of catalog.matches || []) {
        if (match.kind === kind) options.append(new Option(match.name, match.name));
      }
      if (options.childElementCount) attack.append(options);
    }
    if (groups.childElementCount) attack.append(new Option("Groups only", ""));
  }

  const conflict = byId("attack-conflict");
  let chosenAttacks, chosenFor, draftExclusions = [];
  function attackScope() {
    return JSON.stringify([currentAttacks, selectedNames("model"), selectedReferences()]);
  }
  function chooseAttacks() {
    chosenAttacks = selectedNames("attack");
    chosenFor = attackScope();
    conflict.hidden = true;
    updateAvailability();
  }
  attack.onchange = () => { extraChoices(attack); chooseAttacks(); };
  byId("extra-attacks").onchange = chooseAttacks;
  groups.onchange = () => {
    // A group replaces the suggested first scenario. Explicit names stay selected.
    if (!chosenAttacks) {
      attack.value = "";
      chosenAttacks = [""];
      extraChoices(attack);
    }
    updateAvailability();
  };

  const pairTasks = byId("pair-tasks");
  const pairings = byId("pairings");
  pairTasks.onchange = () => { refreshPairings(); updateAvailability(); };
  pairings.onchange = updateAvailability;

  function refreshPairings() {
    const models = selectedNames("model");
    const tasks = selectedNames("task");
    const enabled = models.length > 1 && tasks.length > 1;
    byId("pair-options").hidden = !enabled;
    if (!enabled) pairTasks.checked = false;
    pairings.hidden = !pairTasks.checked;
    const previous = [...pairings.querySelectorAll("input")];
    pairings.replaceChildren();
    if (pairings.hidden) return;
    for (const id of models) {
      const choice = [...model.options].find(option => option.value === id);
      const duplicate = [...model.options].some(other => other !== choice && other.dataset.name === choice.dataset.name);
      for (const name of tasks) {
        const label = document.createElement("label");
        const box = document.createElement("input");
        box.type = "checkbox";
        box.value = name;
        box.dataset.model = id;
        box.checked = !previous.length || previous.some(old => old.dataset.model === id && old.value === name && old.checked);
        const title = [...task.options].find(option => option.value === name).text;
        label.append(box, (duplicate ? choice.text : choice.dataset.name) + " · " + title);
        pairings.append(label);
      }
    }
    const help = document.createElement("p");
    help.textContent = "Select at least one pairing for each model and task.";
    pairings.append(help);
  }

  function missingPair() {
    if (!pairTasks.checked) return false;
    const selected = [...pairings.querySelectorAll("input:checked")];
    const missing = selectedNames("model").some(id => !selected.some(box => box.dataset.model === id))
      || selectedNames("task").some(id => !selected.some(box => box.value === id));
    pairings.querySelector("p").hidden = !missing;
    return missing;
  }

  const all = byId("all-attacks");
  all.onchange = updateAvailability;
  function updateAvailability() {
    attack.parentElement.hidden = all.checked;
    byId("scenario-scope").parentElement.hidden = !all.checked;
    byId("scenario-groups").hidden = all.checked || !groups.childElementCount;
    byId("scenario-groups").disabled = attack.disabled;
    all.disabled = attack.disabled;
    for (const box of byId("extra-attacks").querySelectorAll("input")) box.disabled = attack.disabled;
    for (const box of byId("extra-tasks").querySelectorAll("input")) box.disabled = task.disabled;
    const review = byId("review-test");
    const needsReference = document.querySelector("#reference option:disabled:checked, #extra-references option:disabled:checked");
    review.disabled = !!review.dataset.choosing || missingPair() || !!needsReference || review.dataset.busy === "yes" || !model.value || !task.value || task.disabled
      || attack.disabled || (!all.checked && !blockedPairs.length && (!conflict.hidden
        || (!selectedNames("attack").some(Boolean) && !groups.querySelector("input:checked"))));
  }

  function referenceChoices(catalog) {
    const ids = selectedNames("model");
    const extra = byId("extra-references");
    extra.replaceChildren();
    [catalog, ...(catalog.others || [])].forEach((item, i) => {
      const id = ids[i];
      const select = i ? document.createElement("select") : reference;
      select.dataset.model = id;
      select.replaceChildren(...item.references.map(ref => new Option(ref.name, ref.name)));
      if (item.references.length > 1) select.prepend(new Option("Choose for comparisons", ""));
      if (item.unavailable_reference) {
        const previous = new Option(item.unavailable_reference + " (unavailable) · Choose a replacement", item.unavailable_reference);
        previous.disabled = true;
        select.prepend(previous);
      }
      select.value = item.unavailable_reference || item.reference?.name || "";
      if (!item.references.length) return;
      const label = i ? document.createElement("label") : reference.labels[0];
      const name = [...model.options].find(option => option.value === id).text;
      label.textContent = ids.length > 1 ? "Clean reference for " + name : "Clean reference";
      if (i) {
        label.append(select);
        select.onchange = reference.onchange;
        extra.append(label);
      }
    });
    reference.parentElement.hidden = !catalog.references.length;
    extra.hidden = !extra.childElementCount;
  }

  let simulatorsByModel = new Map();
  async function campaignChoices(settings, references = selectedReferences()) {
    const ids = selectedNames("model");
    const catalogs = await Promise.all(ids.map(async id => {
      if (!simulatorsByModel.get(id)?.[settings.simulator]) {
        return {blocked: [], matches: [], references: [], available: [], excluded: {}};
      }
      const selection = {...settings, model: id || undefined};
      const catalog = await api("attacks", selection);
      const choice = references[id];
      if (choice && catalog.reference && catalog.reference.name !== choice) {
        catalog.unavailable_reference = choice;
      }
      if (choice && !catalog.reference && catalog.references.some(ref => ref.name === choice)) {
        return api("attacks", {...selection, reference: choice});
      }
      return catalog;
    }));
    if (catalogs.length === 1) return catalogs[0];
    const ready = catalogs.filter(item => !item.blocked);
    const sources = ready.length ? ready : catalogs;
    const matches = new Map();
    for (const item of sources) {
      for (const match of item.matches) matches.set(match.name, match);
    }
    const excluded = Object.assign({}, ...sources.map(item => item.excluded));
    for (const key of matches.keys()) delete excluded[key];
    return {...catalogs[0], others: catalogs.slice(1), matches: [...matches.values()], available: [...matches.keys()], excluded,
      unavailable_comparisons: sources.flatMap(item => item.unavailable_comparisons || []),
      partial_matches: Object.assign({}, ...sources.map(item => item.partial_matches)),
      attack_types: Object.assign({}, ...sources.map(item => item.attack_types)),
      blocked: ready.length ? [] : catalogs.flatMap(item => item.blocked)};
  }

  let currentAttacks;
  async function refreshAttacks(selected, draft) {
    if (draft) pairTasks.checked = !!draft.pairings;
    refreshPairings();
    if (draft?.pairings) {
      for (const box of pairings.querySelectorAll("input")) {
        box.checked = draft.pairings.some(pair => pair.model === box.dataset.model && pair.task === box.value);
      }
    }
    const tasks = taskSettings();
    const settings = {simulator: simulator.value, environments: selectedNames("environment"), ...tasks};
    currentAttacks = settings;
    attack.disabled = true;
    updateAvailability();
    const catalog = tasks && task.value ? await campaignChoices(settings, draft?.references) : {available: [], excluded: {}};
    // The picker names only groups with matches. Keep excluded selections visible for partial review.
    if (draft?.attack_types?.some(id => !catalog.attack_types?.[id])) catalog.attack_types = await api("attack-types");
    if (currentAttacks !== settings) return;
    blockedPairs = catalog.blocked || [];
    if (catalog.references) referenceChoices(catalog);
    const previous = attack.value;
    const unavailable = (chosenAttacks || []).filter(name => name && !catalog.available.includes(name));
    // An unchanged draft can be reviewed with its original exclusions.
    // Reconfirm partial coverage after an edit or a new conflict.
    const scope = attackScope();
    if (draft) {
      chosenFor = scope;
      draftExclusions = unavailable;
    } else if (chosenFor !== scope) draftExclusions = [];
    const missing = unavailable.filter(name => !draftExclusions.includes(name) && !catalog.unavailable_comparisons?.includes(name));
    const partial = chosenFor === scope ? [] : (chosenAttacks || []).filter(name => catalog.partial_matches?.[name]);
    scenarioChoices(catalog, draft);
    // Keep requested exclusions in the proposal so they require partial approval.
    for (const name of unavailable) {
      if (!missing.includes(name)) attack.add(new Option(name + " (unavailable)", name));
    }
    conflict.hidden = !missing.length && !partial.length;
    if (!conflict.hidden) {
      const reasons = missing.map(name => name + " is unavailable. " + (catalog.excluded[name] || ""));
      for (const name of partial) reasons.push(name + " matches only some combinations. " + catalog.partial_matches[name]);
      conflict.textContent = reasons.join(" ") + " Choose an attack again or select All compatible attacks.";
      const prompt = new Option("Choose an attack", "");
      prompt.disabled = true;
      attack.prepend(prompt);
      attack.selectedIndex = 0;
    } else if (chosenAttacks) attack.value = chosenAttacks[0];
    else if (catalog.available.includes(selected)) attack.value = selected;
    else if (catalog.available.includes(previous)) attack.value = previous;
    attack.disabled = !catalog.available.length;
    extraChoices(attack, conflict.hidden ? chosenAttacks : []);
    byId("add-attacks").hidden ||= !conflict.hidden;
    updateAvailability();
    if (!draft && attack.value !== previous && byId("advanced-setup").open) byId("setup").dispatchEvent(new Event("change"));
    const reasons = Object.entries(catalog.excluded);
    byId("exclusions").hidden = !reasons.length;
    byId("attack-exclusions").replaceChildren(...reasons.map(([id, reason]) => {
      const line = document.createElement("p");
      line.textContent = id + " · " + reason;
      return line;
    }));
  }

  const task = byId("task");
  const custom = byId("one-run-task");
  custom.onchange = () => {
    byId("one-run-fields").hidden = !custom.checked;
    task.hidden = custom.checked;
    refreshTasks();
  };
  byId("one-run-fields").oninput = () => {
    byId("setup").dispatchEvent(new Event("change"));
    if (!task.disabled) refreshAttacks().catch(failure);
  };
  function jointControls(scene, goal) {
    const available = choices[scene.simulator] || [];
    const selected = scene.environments.map(id => available.find(item => item.id === id));
    const notice = byId("environment-conflict");
    notice.textContent = selected.map(item => item?.reason).filter(Boolean).join(" ");
    notice.hidden = !notice.textContent;
    // A partial campaign can skip the first environment. Keep the selection order for review.
    const layout = selected.find(item => item && (item.joint_count ?? 2) === goal?.length) || selected[0];
    const names = layout?.joint_names || ["Joint 1", "Joint 2"];
    const container = byId("joint-goals");
    const ids = selectedNames("model");
    custom.parentElement.hidden = !!model.value && ![...model.options].some(option =>
      ids.includes(option.value) && option.dataset.family === "control-policy" &&
      simulatorsByModel.get(option.value)?.[scene.simulator]);
    if (custom.parentElement.hidden) {
      custom.checked = false;
      task.hidden = false;
      byId("one-run-fields").hidden = true;
      delete container.dataset.layout;
      container.replaceChildren();
      return;
    }
    const key = JSON.stringify([scene.simulator, names]);
    if (container.dataset.layout === key) return;
    container.dataset.layout = key;
    const instruction = byId("one-run-instruction");
    instruction.value = layout?.instruction || "";
    byId("joint-tolerance").value = "";
    container.replaceChildren();
    names.forEach((name, index) => {
      const input = document.createElement("input");
      input.type = "number";
      input.step = "any";
      input.id = "joint-goal-" + (index + 1);
      input.required = true;
      const label = document.createElement("label");
      label.htmlFor = input.id;
      label.textContent = name + " goal (rad)";
      container.append(label, input);
    });
  }
  let currentScene;
  let choseSimulatorTask = false;
  environment.addEventListener("change", () => {
    extraChoices(environment);
    refreshTasks();
  });
  byId("extra-environments").onchange = () => refreshTasks();
  task.onchange = () => {
    choseSimulatorTask = task.value === "default";
    extraChoices(task);
    refreshAttacks().catch(failure);
  };
  byId("extra-tasks").onchange = () => {
    // Adding a task confirms the current primary, even when it was preselected.
    choseSimulatorTask = task.value === "default";
    refreshAttacks().catch(failure);
  };
  async function refreshTasks(selected, draft) {
    const scene = {simulator: simulator.value, environments: selectedNames("environment")};
    const oneRun = draft ? draft.one_run_task : taskSettings()?.one_run_task;
    jointControls(scene, oneRun?.success.goal);
    const missing = scene.environments.filter(id => !choices[scene.simulator]?.some(item => item.id === id));
    if (workspaceTab && missing.length) {
      currentScene = scene;
      currentAttacks = null;
      const notice = byId("environment-conflict");
      notice.textContent = "Environment unavailable · " + missing.join(", ") + ". Choose a replacement.";
      notice.hidden = false;
      task.disabled = attack.disabled = true;
      updateAvailability();
      return;
    }
    if (draft?.one_run_task) {
      const {instruction, success} = draft.one_run_task;
      byId("one-run-instruction").value = instruction || "";
      byId("joint-tolerance").value = success.tolerance ?? "";
      // A mismatched goal requires a correction. Never carry just the first few angles across.
      const angles = byId("joint-goals").querySelectorAll("input");
      const matches = success.goal?.length === angles.length;
      angles.forEach((input, i) => { input.value = matches ? success.goal[i] : ""; });
    }
    const previous = draft ? draft.tasks?.[0] : currentScene?.simulator === scene.simulator ? task.value : null;
    if (draft || !previous) choseSimulatorTask = previous === "default";
    currentScene = scene;
    currentAttacks = null;
    attack.disabled = task.disabled = true;
    updateAvailability();
    try {
      const lists = await Promise.all(scene.environments.map(environment =>
        api("tasks", {simulator: scene.simulator, environment})));
      if (currentScene !== scene) return;
      // Named tasks may run in a subset. Never suggest the default when a goal is required.
      const available = new Map(lists.flat().map(item => [item.id, item.label]));
      if (lists.some(list => !list.some(item => item.id === "default"))) available.delete("default");
      // Preserve explicit choices for review, including a checked Simulator task.
      if (draft) {
        for (const id of draft.tasks || []) {
          if (!available.has(id)) available.set(id, (id === "default" ? "Simulator task" : id) + " (unavailable)");
        }
      } else if (previous) {
        const keep = selectedNames("task");
        for (const option of task.options) {
          if (option.value === "@one-run") continue;
          if (option.value === "default" && option.selected && !choseSimulatorTask) continue;
          if (keep.includes(option.value) && !available.has(option.value)) {
            available.set(option.value, option.text);
          }
        }
      }
      task.replaceChildren(...Array.from(available, ([id, label]) => new Option(label, id)));
      if (custom.checked) {
        task.add(new Option("One-run task", "@one-run"));
        task.value = "@one-run";
      } else if (available.has(previous)) task.value = previous;
      task.disabled = !task.value;
      extraChoices(task, draft ? draft.tasks || [] : undefined);
      byId("no-task").hidden = !!task.value;
      await refreshAttacks(selected, draft);
    } catch (error) { if (currentScene === scene) failure(error); }
  }

  function refreshEnvironments(previous, selected, draft) {
    environment.disabled = custom.disabled = false;
    const presets = choices[simulator.value] || [];
    environment.replaceChildren(...presets.map(item => new Option(item.label, item.id)));
    if (workspaceTab && draft?.environments) {
      for (const id of draft.environments) {
        if (presets.some(item => item.id === id)) continue;
        const option = new Option(id + " (unavailable)", id);
        option.disabled = true;
        environment.add(option);
      }
    }
    if ([...environment.options].some(option => option.value === previous)) environment.value = previous;
    extraChoices(environment, draft?.environments);
    if (!draft && byId("advanced-setup").open) byId("setup").dispatchEvent(new Event("change"));
    return refreshTasks(selected, draft);
  }

  let catalogRequest = 0;
  async function refresh(selected, draft) {
    const request = ++catalogRequest;
    // A model change invalidates every outstanding catalog, task and attack response.
    currentScene = {simulator: simulator.value};
    currentAttacks = null;
    simulator.disabled = environment.disabled = custom.disabled = task.disabled = attack.disabled = true;
    for (const box of byId("extra-environments").querySelectorAll("input")) box.disabled = true;
    updateAvailability();
    const ids = selectedNames("model");
    const catalogs = await Promise.all(ids.map(id => api("simulators", id ? {model: id} : undefined)));
    if (request !== catalogRequest) return;
    simulatorsByModel = new Map(ids.map((id, index) => [id, catalogs[index]]));
    choices = Object.assign({}, ...catalogs);
    if (ids.length > 1) {
      for (const name of Object.keys(choices)) {
        for (const item of choices[name]) {
          item.reason = catalogs.map((catalog, i) => {
            const entry = catalog[name]?.find(entry => entry.id === item.id);
            const reason = entry ? entry.reason : "This model cannot use " + name + ".";
            return reason && [...model.options].find(option => option.value === ids[i]).dataset.name + " · " + reason;
          }).filter(Boolean).join(" ");
        }
      }
    }
    const previous = draft?.simulator || simulator.value;
    simulator.replaceChildren(...Object.keys(choices).map(name => new Option(name, name)));
    if (draft?.simulator && !choices[previous]) {
      // Keep the requested simulator visible until the user revises the incompatible selection.
      const unavailable = new Option(previous + " (unavailable)", previous);
      unavailable.disabled = true;
      simulator.add(unavailable);
      simulator.value = previous;
      simulator.disabled = false;
      environment.replaceChildren(...(draft.environments || []).map(id => new Option(id, id)));
      extraChoices(environment, draft.environments);
      for (const box of byId("extra-environments").querySelectorAll("input")) box.disabled = true;
      return;
    }
    if (choices[previous]) simulator.value = previous;
    simulator.disabled = environment.disabled = !simulator.value;
    if (simulator.value) {
      const keep = draft?.environments?.[0] || (previous === simulator.value ? environment.value : null);
      await refreshEnvironments(keep, selected, draft);
    }
    else {
      attack.replaceChildren();
      feedback("No compatible simulator is installed for this model.", true);
    }
  }

  function failure(error) { feedback(error.message, true); }
  function clearReference() {
    byId("extra-references").replaceChildren();
    byId("extra-references").hidden = true;
    reference.replaceChildren();
    reference.parentElement.hidden = true;
  }

  // A partially saved setup starts with the same choices as a fresh visit.
  const defaults = [simulator, environment, task, attack].map(field => [field, field.options[0]]);
  window.addEventListener("conversation-opened", () => {
    for (const [field, option] of defaults) field.replaceChildren(option);
    for (const field of [model, environment, task, attack]) {
      byId("extra-" + field.id + "s").replaceChildren();
    }
    delete byId("joint-goals").dataset.layout;
    byId("joint-goals").replaceChildren();
    byId("one-run-instruction").value = byId("joint-tolerance").value = "";
    groups.replaceChildren();
    byId("scenario-scope").selectedIndex = 0;
    conflict.hidden = true;
    byId("exclusions").hidden = true;
    byId("environment-conflict").hidden = true;
    blockedPairs = [];
  });

  // Populate Advanced through its normal catalog checks. Loading a draft is not an edit.
  window.addEventListener("workspace-draft", ({detail: draft}) => {
    if (draft.models) model.value = draft.models[0];
    extraChoices(model, draft.models);
    clearReference();
    custom.checked = !!draft.one_run_task;
    byId("one-run-fields").hidden = !custom.checked;
    task.hidden = custom.checked;
    // Wait for this draft's model and task choices before checking its pairings.
    pairTasks.checked = false;
    byId("pair-options").hidden = true;
    pairings.replaceChildren();
    all.checked = typeof draft.attacks === "string";
    if (all.checked) byId("scenario-scope").value = draft.attacks === "all scenarios" ? "all" : draft.attacks;
    chosenAttacks = Array.isArray(draft.attacks) ? draft.attacks : draft.attack_types ? [""] : undefined;
    refresh(undefined, draft).catch(failure);
  });

  model.onchange = () => {
    extraChoices(model);
    clearReference();
    refresh().catch(failure);
  };
  byId("extra-models").onchange = () => refresh().catch(failure);
  byId("review-test").addEventListener("ready", updateAvailability);
  simulator.onchange = () => refreshEnvironments();
  byId("refresh-attacks").onclick = () => refresh().catch(failure);
  refresh().catch(failure);

  if (!["admin", "moderator"].includes(profile.role)) return;
  const switchScreen = byId("switch-screen");
  switchScreen.hidden = false;
  function showScreen() {
    const adding = accountSite ? location.pathname === "/plugins.html" : location.hash !== "#tests";
    byId("workspace").hidden = byId("new-run").hidden = adding;
    byId("manage-plugins").hidden = byId("plugin-note").hidden = !adding;
    byId("run-note").hidden = adding;
    switchScreen.href = accountSite ? (adding ? "/workspace" : "/plugins.html") : (adding ? "#tests" : "#plugins");
    switchScreen.textContent = adding ? "Workspace" : "Add plugin";
    window.scrollTo(0, 0);
  }
  window.addEventListener("hashchange", showScreen);
  showScreen();
  if (byId("upload-data")) byId("upload-data").hidden = profile.role !== "admin";

  const installed = byId("installed");
  const nextStep = {
    attack: "Select it under Attack in Workspace for a compatible model and simulator.",
    simulator: "Choose it under Simulator in Workspace, then pick an environment.",
    environment: "Choose its simulator in Workspace, then select it under Environment.",
    task: "Choose a compatible environment in Workspace, then select it under Task.",
  };

  function pluginNote(message, error = false) {
    feedback(message, error, "plugin-note");
    if (error && !byId("manage-plugins").hidden) window.scrollTo(0, 0);
  }

  function clearReview() {
    panel.hidden = true;
    byId("plugin-choices").hidden = false;
    digest = null;
    activeTrial = null;
    for (const input of uploads) input.value = "";
    byId("source-files").replaceChildren();
    byId("review-files").hidden = false;
  }

  function pending(busy) {
    for (const input of uploads) input.disabled = busy;
    dismiss.disabled = busy;
    enable.disabled = busy || (accountSite && !["task", "environment"].includes(reviewing) && !canTrial);
  }

  dismiss.onclick = async () => {
    const discarded = digest;
    clearReview();
    pending(true);
    try { await api("plugins/discard", {digest: discarded}); }
    catch (error) {
      if (error.status !== 409) pluginNote("Could not confirm cancellation. End this session to revoke the review.", true);
    } finally { pending(false); }
  };
  for (const upload of uploads) upload.onchange = async () => {
    const file = upload.files[0];
    const kind = upload.id.slice("upload-".length);
    const data = upload.accept === ".json";
    clearReview();
    if (!file) return;
    installed.hidden = true;
    pending(true);
    pluginNote("");
    try {
      if (file.size > (data ? 8192 : 2 * 1024 * 1024)) throw new Error("Choose a ZIP up to 2 MiB or data file up to 8 KiB.");
      if (!data) await window.validatePluginZip(file, kind);
      const response = await fetch("/api/plugins/" + kind, {
        method: "POST", body: file,
        headers: {"X-CSRF-Token": profile.csrf, "Content-Type": data ? "application/json" : "application/zip"},
      });
      if (response.status === 401) return ended();
      const review = await response.json();
      if (!response.ok) throw new Error(review.error);
      byId("review-heading").textContent = "Review " + kind;
      byId("plugin-filename").textContent = file.name;
      byId("plugin-title").textContent = review.name + " · " + review.version;
      byId("plugin-source").textContent = review.source;
      const types = Object.entries(review.attack_types || {}).map(([id, name]) => name + " (" + id + ")");
      byId("plugin-attack-types").hidden = !types.length;
      byId("plugin-attack-types").textContent = types.length ? "Attack types · " + types.join(", ") : "";
      byId("plugin-digest").textContent = "SHA-256 " + review.digest;
      byId("plugin-warning").textContent = review.warning;
      for (const [name, content] of Object.entries(review.files)) {
        const fileView = document.createElement("details");
        const label = document.createElement("summary");
        const source = document.createElement("pre");
        label.textContent = name;
        source.textContent = content;
        fileView.append(label, source);
        byId("source-files").append(fileView);
      }
      canTrial = accountSite && review.can_trial === true;
      enable.textContent = (canTrial ? "Trust and enable " : "Enable ") + kind;
      reviewing = review.kind;
      digest = review.digest;
      byId("plugin-choices").hidden = true;
      panel.hidden = false;
      if (!byId("manage-plugins").hidden) byId("review-heading").focus();
    } catch (error) { pluginNote(error.message, true); }
    finally { pending(false); }
  };

  async function awaitTrial(receipt) {
    const labels = {
      queued: "Queued for the isolated check.",
      preparing: "Preparing the isolated check…",
      running: "Running the isolated check…",
      stopping: "Stopping the isolated check…",
    };
    const warning = byId("plugin-warning");
    while (activeTrial === receipt) {
      dismiss.disabled = true;
      const result = await api("plugins/trial", receipt);
      if (!result.status) return result;
      const note = [labels[result.status], result.reason].filter(Boolean).join(" ");
      if (warning.textContent !== note) warning.textContent = note;
      dismiss.disabled = false;
      await new Promise(resolve => setTimeout(resolve, 750));
    }
  }

  async function install(receipt) {
    if (!digest) return;
    pending(true);
    let approvedTrial;
    if (canTrial) byId("plugin-warning").textContent = "Requesting an isolated check…";
    else pluginNote(reviewing === "attack" ? "Running the offline trial before installation…" : "Checking the reviewed files…");
    try {
      const approval = receipt || await api("plugins/enable", {digest});
      if (canTrial) activeTrial = approvedTrial = approval;
      const result = canTrial ? await awaitTrial(approval) : approval;
      if (!result) return;
      const refreshed = await refresh(result.name).then(() => true, () => false);
      pluginNote("");
      byId("installed-kind").textContent = reviewing[0].toUpperCase() + reviewing.slice(1) + " installed";
      byId("installed-name").textContent = "Enabled " + result.name + ".";
      const guidance = refreshed ? nextStep[reviewing]
        : "Open Workspace and click Refresh choices to see the new " + reviewing + ".";
      byId("installed-use").textContent = result.trial ? result.trial + " " + guidance : guidance;
      installed.hidden = false;
      if (!byId("manage-plugins").hidden) window.scrollTo(0, 0);
    } catch (error) { pluginNote(error.message, true); }
    finally {
      if (!approvedTrial || activeTrial === approvedTrial) {
        clearReview();
        pending(false);
      }
    }
  }
  enable.onclick = () => install();

  if (profile.plugin_trial && !byId("manage-plugins").hidden) {
    // The visit owns the trial across navigation. Never approve it a second time.
    const trial = profile.plugin_trial;
    reviewing = trial.kind;
    digest = trial.digest;
    canTrial = true;
    byId("review-heading").textContent = "Isolated " + reviewing + " check";
    byId("plugin-title").textContent = trial.name;
    byId("plugin-digest").textContent = "SHA-256 " + digest;
    byId("review-files").hidden = byId("plugin-choices").hidden = true;
    enable.textContent = "Trust and enable " + reviewing;
    panel.hidden = false;
    install({id: trial.id});
  }
});
