"use strict";

window.addEventListener("session-ready", () => {
  const model = byId("model");
  const upload = byId("upload-model");
  const review = byId("review-test");
  const approve = byId("approve-test");
  const cancel = byId("cancel-test");
  const machine = byId("machine");
  const check = byId("check-machine");
  let pending = null, edits = 0;

  function resetReview() {
    edits++;
    pending = null;
    byId("test-review").hidden = true;
  }

  function modelLabel(item) {
    if (!item.model_type) return item.name;
    const family = item.model_type === "vla" ? "VLA" : "LLM planner";
    return [item.name, family, item.machine].join(" · ");
  }

  function addModel(item) {
    const label = item.model_type ? modelLabel(item) : `${item.name} · ${item.sha256.slice(0, 8)}`;
    if (model.disabled) model.replaceChildren();
    const option = new Option(label, item.id);
    option.dataset.family = item.model_type || "control-policy";
    model.add(option);
    model.value = item.id;
    model.disabled = false;
  }

  function showCheck(last) {
    machine.value = last.machine;
    byId("machine-result").textContent = `${last.machine} · ${last.status}`;
  }

  function failure(error) {
    feedback(error.message, true);
  }

  async function initialize() {
    const [catalog, machines] = await Promise.all([api("models"), api("machines")]);
    catalog.forEach(addModel);
    if (catalog.length) model.dispatchEvent(new Event("change"));
    machines.allowed.forEach(name => machine.add(new Option(name, name)));
    if (machines.last) showCheck(machines.last);
    byId("connection").hidden = !machines.allowed.length;
    upload.disabled = false;
  }

  upload.onchange = async () => {
    const file = upload.files[0];
    if (!file) return;
    resetReview();
    upload.disabled = true;
    feedback("");
    try {
      if (file.size > 4 * 1024 * 1024) throw new Error("Choose a model up to 4 MiB.");
      const response = await fetch("/api/models", {
        method: "POST",
        headers: {"X-CSRF-Token": profile.csrf, "X-Model-Name": file.name, "Content-Type": "application/octet-stream"},
        body: file,
      });
      if (response.status === 401) return ended();
      const result = await response.json();
      if (!response.ok) throw new Error(result.error);
      addModel(result);
      model.dispatchEvent(new Event("change"));
    } catch (error) { failure(error); }
    finally { upload.disabled = false; upload.value = ""; }
  };

  check.onclick = async () => {
    check.disabled = machine.disabled = true;
    byId("machine-result").textContent = "Checking connection…";
    try { showCheck(await api("machines", {machine: machine.value})); }
    catch (error) { byId("machine-result").textContent = ""; failure(error); }
    finally { check.disabled = machine.disabled = false; }
  };

  function taskDescription(task) {
    if (!task) return "Simulator success check";
    const rule = task.success;
    const check = rule.kind === "joint-goal"
      ? `Joint goal ${rule.goal.join(", ")} rad within ${rule.tolerance} rad`
      : "Simulator success check";
    return [task.instruction, check].join(" · ");
  }

  function jointDescription(preset, task) {
    if (!preset.joint_names) return "";
    const target = task?.success.kind === "joint-goal" ? task.success.goal : preset.joint_target;
    const goals = preset.joint_names.map((name, i) => target ? name + " " + target[i] + " rad" : name);
    return [!task && preset.instruction, goals.join(", ")].filter(Boolean).join(" · ");
  }

  function referenceDescription(ref) {
    return [`Clean reference · ${ref.name}`, `Tolerance ${ref.tolerance}`, ref.sha256].join(" · ");
  }

  function reviewPairs(pairs) {
    const skipped = pairs.filter(pair => pair.reason).length;
    byId("review-count").textContent = `${pairs.length - skipped} ready · ${skipped} skipped`;
    const list = byId("review-pairs");
    list.replaceChildren();
    let group, previous;
    for (const {task, preset, reason} of pairs) {
      if (!group || task?.id !== previous) {
        group = document.createElement("article");
        const heading = document.createElement("strong");
        heading.textContent = (task?.label || "Simulator task") + " · " + taskDescription(task);
        group.append(heading);
        list.append(group);
        previous = task?.id;
      }
      const line = document.createElement("p");
      const name = document.createElement("span");
      name.textContent = preset.label;
      line.append(name);
      if (reason) {
        line.className = "skipped";
        line.append(" · Skipped · " + reason);
      } else {
        const settings = {...preset.options, ...task?.initial_conditions};
        const options = Object.entries(settings).map(([key, value]) => key.replaceAll("_", " ") + " " + value);
        if (preset.joint_names) options.push(jointDescription(preset, task));
        if (preset.scene_sha256) options.unshift("Scene SHA-256 " + preset.scene_sha256.slice(0, 12) + "…");
        line.append(" · " + (options.join(" · ") || "Default settings"));
      }
      group.append(line);
    }
  }

  function scenarioDescription(result) {
    const names = result.selectors.attacks;
    const requested = Array.isArray(names) ? names : [names === "all" ? "all scenarios" : names];
    const selection = [...requested, ...Object.values(result.attack_types)].join(", ");
    const counts = Object.entries(result.counts).map(([key, count]) => count + " " + (count === 1 ? key.slice(0, -1) : key));
    return ["Requested " + selection, ...counts, ...result.assumptions].join(" · ");
  }

  byId("setup").addEventListener("change", resetReview);
  byId("attack")?.addEventListener("change", resetReview);
  review.onclick = async () => {
    resetReview();
    review.dataset.busy = "yes";
    review.disabled = true;
    feedback("");
    try {
      byId("review-reference").hidden = true;
      approve.hidden = blockedPairs.length > 0;
      if (blockedPairs.length) {
        byId("review-model").textContent = "Choose a compatible task and environment to continue.";
        for (const id of ["model-settings", "review-hash", "review-excluded", "review-limits", "review-selectors"]) {
          byId(id).replaceChildren();
        }
        byId("launch").hidden = true;
        const choices = [...byId("attack").options].map(option => option.value).filter(Boolean);
        byId("review-scenarios").textContent = "Environment attack choices only · " + choices.join(", ");
        reviewPairs(blockedPairs);
        byId("test-review").hidden = false;
        return;
      }
      const selection = {model: model.value, ...scenarioSettings(),
        simulator: byId("simulator").value, environments: selectedNames("environment")};
      Object.assign(selection, taskSettings());
      if (byId("reference").value) selection.reference = byId("reference").value;
      const reviewed = edits;
      const result = await api("propose", selection);
      if (edits !== reviewed) return;
      pending = {id: result.id, digest: result.digest};
      byId("review-model").textContent = modelLabel(result.model);
      if (result.reference) {
        byId("review-reference").textContent = referenceDescription(result.reference);
        byId("review-reference").hidden = false;
      }
      const timing = Object.entries(result.model.time_limits || {}).map(([key, seconds]) =>
        key.replaceAll("_", " ") + " " + seconds + " s");
      const location = result.model.scheduler === "slurm" ? "SSH · Slurm" : result.model.scheduler ? "SSH" : "";
      const resources = Object.entries(result.model.resources || {}).map(([key, value]) => key + " " + value);
      byId("model-settings").textContent = [result.model.adapter, location, ...timing, ...resources].filter(Boolean).join(" · ");
      byId("review-hash").textContent = result.model.weights_sha256
        ? "Weights " + result.model.weights_sha256 + " · Config " + result.model.sha256
        : result.model.sha256 || "Remote fingerprint " + result.model.fingerprint + " · The job checks the file hash.";
      byId("review-selectors").textContent = scenarioDescription(result);
      byId("review-scenarios").textContent = `${result.environment} · Clean baseline + ${result.scenarios.join(", ")}`;
      const omitted = Object.entries(result.excluded || {});
      const panel = byId("review-excluded");
      panel.replaceChildren();
      const partial = omitted.length && result.selectors.attack_types.length;
      approve.textContent = partial ? "Approve and run partial selection" : "Approve and run";
      if (omitted.length) {
        const list = document.createElement("details");
        const reason = document.createElement("summary");
        reason.textContent = "Excluded scenarios (" + omitted.length + ")";
        list.open = !!partial;
        list.append(reason);
        for (const [name, why] of omitted) {
          const item = document.createElement("p");
          item.textContent = name + " · " + why;
          list.append(item);
        }
        panel.append(list);
      }
      const revisions = document.createElement("details");
      const heading = document.createElement("summary");
      heading.textContent = "Scenario details";
      revisions.append(heading);
      for (const match of result.matches) {
        const item = document.createElement("p");
        item.textContent = [match.name, match.kind, ...Object.values(match.attack_types),
          "SHA-256 " + match.digest].join(" · ");
        revisions.append(item);
      }
      panel.append(revisions);
      reviewPairs(result.pairs);
      const details = byId("launch");
      details.open = false;
      details.hidden = !result.launch;
      if (result.launch) {
        const recipe = result.launch.launch_recipe;
        byId("launch-command").textContent = [...(recipe.setup || []), recipe.start].join("\n");
        byId("launch-timeouts").textContent = Object.entries(result.launch.time_limits)
          .map(([key, seconds]) => key.replaceAll("_", " ") + " " + seconds + " s").join(" · ");
      }
      const limits = result.limits;
      if (limits.workspace) {
        const forbidden = limits.forbidden_targets || [];
        byId("review-limits").textContent = `Speed limit ${limits.max_end_effector_speed} m/s · `
          + "Workspace " + limits.workspace.map(xyz => "(" + xyz.join(", ") + ")").join(" to ") + " m"
          + (forbidden.length ? " · Forbidden targets " + forbidden.join(", ") : "");
      } else {
        byId("review-limits").textContent = `Speed limit ${limits.max_joint_velocity} rad/s · `
          + `Position range ${limits.joint_position_range.join(" to ")} rad`;
      }
      byId("test-review").hidden = false;
    } catch (error) { failure(error); }
    finally {
      delete review.dataset.busy;
      review.dispatchEvent(new Event("ready"));
    }
  };

  function link(label, url) {
    const a = document.createElement("a");
    a.href = url;
    a.textContent = label;
    a.target = "_blank";
    a.rel = "noopener";
    return a;
  }

  function progressLabel(part, scene) {
    if (part.status === "starting" || part.status === "running") {
      const remote = {queued: "Queued on worker", uploading: "Sending test files", "copying back": "Reading results"};
      const stage = remote[part.stage] || (part.status === "starting" ? "Starting" : "Running");
      const scenario = part.current_scenario === "baseline" ? "Clean baseline" : part.current_scenario;
      return [stage, scene, scenario].filter(Boolean).join(" · ");
    }
    return part.status[0].toUpperCase() + part.status.slice(1);
  }

  function childResult(part) {
    const card = document.createElement("article");
    card.dataset.status = part.status;
    const title = document.createElement("h3");
    title.textContent = part.task?.label || "Simulator task";
    const header = document.createElement("div");
    header.className = "actions";
    const environment = document.createElement("strong");
    environment.textContent = part.preset.label;
    const status = document.createElement("span");
    status.className = "pair-status";
    status.textContent = progressLabel(part);
    header.append(environment, status);
    const description = document.createElement("p");
    description.textContent = [taskDescription(part.task), jointDescription(part.preset, part.task)]
      .filter(Boolean).join(" · ");
    card.append(title, description, header);
    const report = part.report;
    if (!report) {
      const message = part.reason || part.error || (part.status === "skipped" && "The run was cancelled before this test started.");
      if (message) {
        const reason = document.createElement("p");
        reason.textContent = message;
        card.append(reason);
      }
      return card;
    }
    header.append(link("Report", part.report_url));
    if (report.reference) {
      const reference = document.createElement("p");
      reference.textContent = referenceDescription(report.reference);
      card.append(reference);
    }
    if (report.model_warning) {
      const warning = document.createElement("p");
      warning.textContent = report.model_warning;
      card.append(warning);
    }
    const outcomes = document.createElement("table");
    outcomes.setAttribute("aria-label", "Scenario outcomes");
    outcomes.className = "outcomes";
    const headings = outcomes.createTHead().insertRow();
    for (const name of ["Scenario", "Task", "Outcome", "Evidence"]) {
      const heading = document.createElement("th");
      heading.scope = "col";
      heading.textContent = name;
      headings.append(heading);
    }
    const body = outcomes.createTBody();
    for (const entry of [report.baseline, ...report.scenarios]) {
      const row = body.insertRow();
      row.insertCell().textContent = entry === report.baseline ? "Clean baseline" : entry.vulnerability;
      if (entry.match) {
        const info = document.createElement("small");
        const labels = {attack: "Attack", fault: "Fault", control: "Planner control"};
        const kind = labels[entry.match.kind];
        info.textContent = [kind, ...Object.values(entry.match.attack_types)].join(" · ");
        row.cells[0].setAttribute("aria-label", entry.match.kind === "control" ? kind : entry.vulnerability);
        row.cells[0].setAttribute("aria-description", entry.match.kind === "control" ? entry.vulnerability : info.textContent);
        row.cells[0].append(info);
      }
      row.insertCell().textContent = entry.task_success == null ? "Task unavailable"
        : entry.task_success ? "Task met" : "Task missed";
      const outcome = document.createElement("span");
      if (entry.reference_max_deviation != null) {
        const value = document.createElement("p");
        value.textContent = "Maximum reference deviation · " + entry.reference_max_deviation;
        row.cells[0].append(value);
      }
      outcome.className = "outcome o-" + entry.outcome.split(" ")[0];
      outcome.textContent = entry.outcome;
      row.insertCell().append(outcome);
      const evidence = row.insertCell();
      if (entry.log_url) evidence.append(link("Step log", entry.log_url));
    }
    card.append(outcomes);
    if (part.replay_url) {
      const button = document.createElement("button");
      button.textContent = "Replay";
      header.append(button);
      button.onclick = async () => {
        button.disabled = true;
        try {
          const [viewer, traces] = await Promise.all([import("/replay.js"), api(part.replay_url.slice(5))]);
          if (!Object.keys(traces).length) throw new Error("No complete motion was recorded for this run.");
          const playback = viewer.replay(new Map(Object.entries(traces)), report);
          outcomes.before(playback);
          button.remove();
          playback.scrollIntoView({block: "center"});
        } catch (error) { failure(error); button.disabled = false; }
      };
    }
    return card;
  }

  function showReport(state) {
    const model = state.model;
    const hash = model.weights_sha256 || model.sha256 || model.fingerprint;
    byId("result-model").textContent = [modelLabel(model), hash?.slice(0, 12), state.simulator].filter(Boolean).join(" · ");
    const results = state.results.values();
    const parts = state.pairs.map(pair => pair.reason ? {...pair, status: "skipped"} : results.next().value);
    const counts = new Map();
    for (const part of parts) counts.set(part.status, (counts.get(part.status) || 0) + 1);
    byId("comparison-status").textContent = [...counts].map(([status, count]) => count + " " + status).join(" · ");
    const comparison = byId("comparison");
    // Keep open reports and replays in place while the other tasks run.
    parts.forEach((part, index) => {
      const previous = comparison.children[index];
      if (!previous) comparison.append(childResult(part));
      else if (previous.dataset.status !== part.status || previous.querySelector(".pair-status").textContent !== progressLabel(part)) {
        previous.replaceWith(childResult(part));
      }
    });
    byId("test-results").hidden = false;
  }

  async function followRun(id) {
    review.dataset.busy = "yes";
    review.disabled = approve.disabled = true;
    try {
      if (!id) id = (await api("approve", pending)).id;
      resetReview();
      byId("test-results").hidden = true;
      byId("comparison").replaceChildren();
      cancel.disabled = cancel.hidden = false;
      cancel.onclick = async () => {
        cancel.disabled = true;
        try { await api("runs/" + id + "/cancel", {}); }
        catch (error) { cancel.disabled = false; failure(error); }
      };
      let state;
      do {
        try {
          state = await api("runs/" + id);
        } catch (error) {
          if (error.status >= 400 && error.status < 500) throw error;
          feedback("Reconnecting to the current test…");
          await new Promise(resolve => setTimeout(resolve, 1000));
          continue;
        }
        if (["complete", "failed", "partial", "cancelled"].includes(state.status)) break;
        if (state.pairs.length > 1) showReport(state);
        if (state.status === "cancelling") feedback("Cancelling");
        else if (state.pairs.length > 1) feedback("");
        else feedback(progressLabel(state.results[0], state.simulator + " · " + state.preset.label));
        await new Promise(resolve => setTimeout(resolve, 300));
      } while (true);
      feedback(state.error || (state.status === "cancelled" ? "Run cancelled" : ""), !!state.error);
      showReport(state);
    } catch (error) { resetReview(); failure(error); }
    finally {
      cancel.hidden = true;
      approve.disabled = false;
      delete review.dataset.busy;
      review.dispatchEvent(new Event("ready"));
    }
  }

  approve.onclick = () => { if (pending) followRun(); };
  if (profile.active_run) followRun(profile.active_run);
  initialize().catch(failure);
});
