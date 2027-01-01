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
  let uploadError;

  function discard(proposal) {
    return api("campaign/discard", {id: proposal.id}).catch(failure);
  }

  function resetReview() {
    edits++;
    if (pending) discard(pending);
    pending = null;
    byId("test-review").hidden = true;
  }

  function modelLabel(item) {
    if (item.manifest) return [item.name, item.manifest.checkpoint, item.manifest.revision.slice(0, 8)].join(" · ");
    if (!item.model_type) return item.name + " · " + item.sha256.slice(0, 8);
    const family = item.model_type === "vla" ? "VLA" : "LLM planner";
    return [item.name, family, item.machine].join(" · ");
  }

  function addModel(item) {
    if (workspaceTab) {
      // A retry can use another picker. Keep unrelated run notices and pending checkpoint choices.
      if (byId("run-note").textContent === uploadError) feedback("");
      uploadError = undefined;
      if (byId("model-feedback").classList.contains("error")) byId("model-answer").hidden = true;
    }
    if ([...model.options].some(option => option.value === item.id)) {
      model.value = item.id;
      return;
    }
    const label = item.model_type ? modelLabel(item) : `${item.name} · ${item.sha256.slice(0, 8)}`;
    if (model.disabled) model.replaceChildren();
    const choice = new Option(label, item.id);
    choice.dataset.name = item.name;
    if (workspaceTab) {
      const pin = item.manifest;
      if (pin) choice.dataset.checkpoint = pin.checkpoint;
      choice.dataset.source = pin ? "Rev. " + pin.revision.slice(0, 12) + " · " + pin.size.toLocaleString() + " bytes"
        : "Private upload · " + item.sha256.slice(0, 8);
      choice.title = pin ? [pin.repository, pin.checkpoint, pin.revision].join(" · ") : "SHA-256 " + item.sha256;
    }
    if (item.manifest) choice.dataset.linked = "yes";
    choice.dataset.family = item.model_type || "control-policy";
    model.add(choice);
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

  function uploadFailure(error) {
    uploadError = error.message;
    failure(error);
  }

  async function initialize() {
    const [catalog, machines] = await Promise.all([api("models"), accountSite ? {allowed: []} : api("machines")]);
    if (!workspaceTab) {
      catalog.forEach(addModel);
      if (catalog.length) model.dispatchEvent(new Event("change"));
    }
    if (machine) {
      machines.allowed.forEach(name => machine.add(new Option(name, name)));
      if (machines.last) showCheck(machines.last);
      byId("connection").hidden = !machines.allowed.length;
    }
    if (accountSite) linkedModels(model, addModel, resetReview);
    if (workspaceTab) {
      const options = byId("model-options");
      const saved = byId("saved-upload");
      options.querySelector("summary").textContent = "Saved uploads & links";
      options.addEventListener("toggle", async () => {
        if (!options.open) return;
        try {
          const items = await api("conversations/uploads");
          saved.replaceChildren(new Option("Choose an upload", ""),
            ...items.map(item => new Option(modelLabel(item), item.id)));
          byId("reuse-upload").hidden = !items.length;
        } catch (error) { failure(error); }
      });
      byId("reuse-upload").onsubmit = async event => {
        event.preventDefault();
        const id = saved.value;
        const current = profile.conversation;
        resetReview();
        byId("use-upload").disabled = true;
        try {
          const item = await window.workspaceHistory.edit(() => api("conversations/uploads", {id}));
          if (current !== profile.conversation) return;
          addModel(item);
          model.dispatchEvent(new Event("change"));
          window.dispatchEvent(new CustomEvent("workspace-upload", {detail: item}));
        } catch (error) { if (current === profile.conversation) uploadFailure(error); }
        finally { byId("use-upload").disabled = false; }
      };
      window.addEventListener("conversation-opened", ({detail}) => {
        model.replaceChildren(new Option("Select a model above", ""));
        model.disabled = true;
        detail.models.forEach(addModel);
      });
    }
    upload.disabled = false;
    window.dispatchEvent(new Event("models-ready"));
  }

  upload.onchange = async () => {
    const file = upload.files[0];
    if (!file) return;
    const current = profile.conversation;
    resetReview();
    upload.disabled = true;
    feedback("");
    try {
      if (file.size > 4 * 1024 * 1024) throw new Error("Choose a model up to 4 MiB.");
      const response = await fetch("/api/models", {
        method: "POST",
        headers: {...window.workspaceHistory?.headers(), "X-CSRF-Token": profile.csrf, "X-Model-Name": file.name, "Content-Type": "application/octet-stream"},
        body: file,
      });
      if (response.status === 401) return ended();
      const result = await response.json();
      if (current !== profile.conversation) return;
      if (!response.ok) throw new Error(result.error);
      window.workspaceHistory?.saved(response);
      addModel(result);
      model.dispatchEvent(new Event("change"));
      window.dispatchEvent(new CustomEvent("workspace-upload", {detail: result}));
    } catch (error) { if (current === profile.conversation) uploadFailure(error); }
    finally { upload.disabled = false; upload.value = ""; }
  };

  if (check) check.onclick = async () => {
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
    const pin = ref.manifest;
    const version = pin ? [pin.repository, pin.checkpoint, "Revision " + pin.revision, pin.size.toLocaleString() + " bytes"].join(" · ") : ref.sha256;
    return [`Clean reference · ${ref.name}`, `Tolerance ${ref.tolerance}`, version].join(" · ");
  }

  function reviewPairs(pairs) {
    const skipped = pairs.filter(pair => pair.reason).length;
    byId("review-count").textContent = `${pairs.length - skipped} ready · ${skipped} skipped`;
    const list = byId("review-pairs");
    list.replaceChildren();
    let group, previous;
    for (const {model, task, preset, reason, scenarios, excluded, reference, requirements} of pairs) {
      const key = [model?.id, task?.id].join("/");
      if (!group || key !== previous) {
        group = document.createElement("article");
        const heading = document.createElement("strong");
        heading.textContent = [model && modelLabel(model), task?.label || "Simulator task", taskDescription(task)]
          .filter(Boolean).join(" · ");
        group.append(heading);
        list.append(group);
        previous = key;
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
        if (requirements) {
          const {cpu, ram_mib, gpu_mib, cache_bytes} = requirements;
          const needs = [cpu + " CPU cores", ram_mib + " MiB RAM"];
          if (gpu_mib) needs.push(gpu_mib + " MiB on one GPU");
          if (cache_bytes) needs.push(cache_bytes.toLocaleString() + " bytes of model cache");
          line.append(document.createElement("br"), needs.join(" · "));
        }
        if (pairs.length > 1 && scenarios) {
          line.append(document.createElement("br"), "Clean baseline + " + scenarios.join(", "));
          if (reference) line.append(document.createElement("br"), referenceDescription(reference));
          for (const [name, why] of Object.entries(excluded)) {
            line.append(document.createElement("br"), name + " · " + why);
          }
        }
      }
      group.append(line);
    }
  }

  function limitDescription(limits) {
    if (!limits) return "Skipped";
    if (limits.workspace) {
      const forbidden = limits.forbidden_targets || [];
      return `Speed limit ${limits.max_end_effector_speed} m/s · `
        + "Workspace " + limits.workspace.map(xyz => "(" + xyz.join(", ") + ")").join(" to ") + " m"
        + (forbidden.length ? " · Forbidden targets " + forbidden.join(", ") : "");
    }
    return `Speed limit ${limits.max_joint_velocity} rad/s · Position range ${limits.joint_position_range.join(" to ")} rad`;
  }

  function modelSettings(result) {
    const panel = byId("model-settings");
    panel.replaceChildren();
    byId("review-limits").textContent = byId("review-hash").textContent = "";
    if (result.reference && result.pairs.length === 1) {
      byId("review-reference").textContent = referenceDescription(result.reference);
      byId("review-reference").hidden = false;
    }
    for (const item of result.models) {
      const pin = item.manifest;
      if (!pin) continue;
      const source = document.createElement("p");
      const provider = pin.provider === "github" ? "GitHub" : "Hugging Face";
      source.textContent = [provider, pin.repository, pin.checkpoint, pin.adapter, "Revision " + pin.revision,
        pin.size.toLocaleString() + " bytes"].join(" · ");
      const list = document.createElement("details");
      const heading = document.createElement("summary");
      heading.textContent = "Required files (" + pin.files.length + ")";
      list.append(heading);
      for (const file of pin.files) {
        const line = document.createElement("p");
        line.textContent = [file.path, file.size.toLocaleString() + " bytes", file.digest].join(" · ");
        list.append(line);
      }
      panel.append(source, list);
      if (result.models.length === 1) {
        byId("review-limits").textContent = limitDescription(result.limits);
        return;
      }
    }
    const details = document.createElement("details");
    const heading = document.createElement("summary");
    heading.textContent = "Model settings";
    details.append(heading);
    for (const item of result.models) {
      const timing = Object.entries(item.time_limits || {}).map(([key, seconds]) =>
        key.replaceAll("_", " ") + " " + seconds + " s");
      const location = item.scheduler === "slurm" ? "SSH · Slurm" : item.scheduler ? "SSH" : "";
      const resources = Object.entries(item.resources || {}).map(([key, value]) => key + " " + value);
      const settings = [item.adapter || "NumPy control policy", location, ...timing, ...resources].filter(Boolean).join(" · ");
      const hash = item.manifest ? item.manifest.revision : item.weights_sha256 ? "Weights " + item.weights_sha256 + " · Config " + item.sha256
        : item.sha256 || "Remote fingerprint " + item.fingerprint + " · The job checks the file hash.";
      if (result.models.length === 1) {
        panel.textContent = settings;
        byId("review-hash").textContent = hash;
        byId("review-limits").textContent = limitDescription(result.limits);
        return;
      }
      const limits = result.pairs.find(row => row.model.id === item.id && !row.reason)?.limits;
      const line = document.createElement("p");
      line.textContent = [modelLabel(item), hash, settings, limitDescription(limits)].join(" · ");
      details.append(line);
    }
    panel.append(details);
  }

  function scenarioDescription(result) {
    const names = result.selectors.attacks;
    const requested = Array.isArray(names) ? names : [names === "all" ? "all scenarios" : names];
    const selection = [...requested, ...Object.values(result.attack_types)].join(", ");
    const counts = Object.entries(result.counts).map(([key, count]) => count + " " + (count === 1 ? key.slice(0, -1) : key));
    return ["Requested " + selection, ...counts, ...result.assumptions].join(" · ");
  }

  function showProposal(result) {
    approve.hidden = false;
    if (accountSite) {
      approve.disabled = !(result.can_approve ?? result.pool);
      byId("approval-note").textContent = approve.disabled ? result.approval_block ?? profile.worker_block : "";
      byId("approval-note").hidden = !approve.disabled;
    }
    byId("review-reference").hidden = true;
    pending = {id: result.id, digest: result.digest};
    if (result.partial) pending.partial = true;
    byId("review-model").textContent = result.models.length === 1 && !result.model.model_type
      ? result.model.name : result.models.map(modelLabel).join(" · ");
    modelSettings(result);
    byId("review-selectors").textContent = scenarioDescription(result);
    const varied = result.pairs.some(pair => !pair.reason && pair.scenarios.join() !== result.scenarios.join());
    byId("review-scenarios").textContent = result.environment + (varied
      ? " · Each combination has its own baseline and scenarios." : " · Clean baseline + " + result.scenarios.join(", "));
    const omitted = result.pairs.length > 1 ? [] : Object.entries(result.excluded || {});
    const panel = byId("review-excluded");
    panel.replaceChildren();
    const partial = result.partial;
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
    const matches = result.pairs.flatMap(pair => pair.matches || []);
    for (const match of new Map(matches.map(item => [item.digest, item])).values()) {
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
    byId("test-review").hidden = false;
    if (accountSite) byId("test-review").scrollIntoView({block: "nearest"});
  }

  window.addEventListener("workspace-preview", event => {
    if (event.detail.id !== pending?.id) resetReview();
    showProposal(event.detail);
  });
  window.addEventListener("workspace-reset", resetReview);
  byId("cancel-proposal").onclick = resetReview;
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
      const selection = campaignSettings();
      const reviewed = edits;
      const result = await api("propose", selection);
      if (edits !== reviewed) return discard(result);
      showProposal(result);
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
    if (url.startsWith("/api/conversations/")) {
      a.download = label === "Report" ? "report.txt" : "steps.jsonl";
    }
    return a;
  }

  function progressLabel(part, scene) {
    if (part.index != null) {
      const status = part.status[0].toUpperCase() + part.status.slice(1);
      const progress = part.completed + " of " + (part.total || part.scenarios.length + 1);
      const source = {private: "Private upload", fetched: "Fetched", reused: "Reused"};
      return [status, progress, source[part.reuse]].filter(Boolean).join(" · ");
    }
    if (part.status === "starting" || part.status === "running") {
      const remote = {queued: accountSite ? "Queued" : "Queued on worker", uploading: "Sending test files", "copying back": "Reading results"};
      const stage = remote[part.stage] || (part.status === "starting" ? "Starting" : "Running");
      const scenario = part.current_scenario === "baseline" ? "Clean baseline" : part.current_scenario;
      return [stage, scene, scenario].filter(Boolean).join(" · ");
    }
    return part.status[0].toUpperCase() + part.status.slice(1);
  }

  function childResult(part, id) {
    const card = document.createElement("article");
    card.dataset.status = part.status;
    card.dataset.reason = part.reason || "";
    const title = document.createElement("h3");
    title.textContent = [modelLabel(part.model), part.task?.label || "Simulator task"].join(" · ");
    const header = document.createElement("div");
    header.className = "actions";
    const environment = document.createElement("strong");
    environment.textContent = part.preset.label;
    const status = document.createElement("span");
    status.className = "pair-status";
    status.textContent = progressLabel(part);
    header.append(environment, status);
    const description = document.createElement("p");
    description.textContent = [taskDescription(part.task), !part.reason && jointDescription(part.preset, part.task)]
      .filter(Boolean).join(" · ");
    card.append(title, description, header);
    if (part.index != null) {
      const details = document.createElement("p");
      const pin = part.model.manifest;
      details.textContent = pin ? "Revision " + pin.revision : "SHA-256 " + part.model.sha256;
      card.append(details);
      if (id && ["queued", "preparing", "running", "stopping"].includes(part.status)) {
        const remaining = document.createElement("span");
        remaining.className = "session-remaining";
        header.append(remaining);
        if (part.status !== "stopping") {
          const button = document.createElement("button");
          button.className = "secondary cancel-job";
          button.textContent = "Cancel job";
          button.onclick = async () => {
            button.disabled = true;
            try { await api("runs/" + id + "/cancel", {index: part.index}); }
            catch (error) { button.disabled = false; failure(error); }
          };
          header.append(button);
        }
      }
    }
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

  function showReport(state, id) {
    if (state.can_cancel === false) id = null;
    byId("result-model").textContent = [...state.models.map(model => {
      const hash = model.weights_sha256 || model.sha256 || model.fingerprint;
      return [model.model_type ? modelLabel(model) : model.name, hash?.slice(0, 12)].filter(Boolean).join(" · ");
    }), state.simulator].join(" · ");
    const results = state.results.values();
    const parts = state.pairs.map(pair => pair.reason ? {...pair, status: "skipped"} : results.next().value);
    const counts = new Map();
    for (const part of parts) counts.set(part.status, (counts.get(part.status) || 0) + 1);
    byId("comparison-status").textContent = ["complete", "running", "starting", "preparing", "queued", "stopping", "failed", "interrupted", "invalid", "cancelled", "skipped"]
      .filter(status => counts.has(status)).map(status => counts.get(status) + " " + status).join(" · ");
    const comparison = byId("comparison");
    // Keep open reports and replays in place while the other tasks run.
    parts.forEach((part, index) => {
      const previous = comparison.children[index];
      if (!previous) comparison.append(childResult(part, id));
      else if (previous.dataset.status !== part.status || previous.dataset.reason !== (part.reason || "")
        || previous.querySelector(".pair-status").textContent !== progressLabel(part)) {
        previous.replaceWith(childResult(part, id));
      }
      const remaining = comparison.children[index].querySelector(".session-remaining");
      if (remaining) {
        const minutes = Math.ceil(state.remaining / 60);
        remaining.textContent = Math.floor(minutes / 60) + "h " + minutes % 60 + "m left in session";
      }
    });
    byId("test-results").hidden = false;
  }

  const picker = byId("run-history");
  const rerun = byId("review-rerun");
  let runs = [], display = 0;

  async function reviewRerun(state, view) {
    resetReview();
    const reviewed = edits;
    rerun.disabled = true;
    feedback("Checking saved inputs…");
    try {
      const result = await api("rerun", {id: state.id});
      if (view !== display || edits !== reviewed) return discard(result);
      result.models.forEach(addModel);
      window.dispatchEvent(new CustomEvent("workspace-draft", {detail: state.selection}));
      feedback("");
      showProposal(result);
    } catch (error) {
      if (view !== display) return;
      byId("advanced-setup").open = true;
      failure(error);
    } finally {
      if (view === display) rerun.disabled = false;
    }
  }

  function showApproval(state) {
    const {proposal} = state;
    const partial = proposal.partial ? "Partial selection" : "Full selection";
    byId("approval-credit").textContent = "Approved by " + state.approved_by + " · " + partial;
    const work = byId("approved-work");
    work.replaceChildren();
    function paragraph(...lines) {
      const item = document.createElement("p");
      item.textContent = lines.filter(Boolean).join("\n");
      work.append(item);
    }
    paragraph(proposal.environment + " · " + proposal.simulator_revision, ...proposal.assumptions);
    for (const pair of proposal.pairs) {
      const model = pair.model;
      paragraph(model.name + " · " + pair.preset.label, taskDescription(pair.task),
        model.manifest ? model.manifest.checkpoint + " · " + model.manifest.revision : model.sha256,
        pair.preset.scene_sha256, pair.reference && referenceDescription(pair.reference),
        pair.reason || limitDescription(pair.limits),
        ...(pair.matches || []).map(match => match.name + " · " + match.digest),
        ...Object.entries(pair.excluded || {}).map(([name, reason]) => "Excluded " + name + " · " + reason));
    }
    paragraph("Proposal · " + proposal.digest);
  }

  function showRuns(selected) {
    picker.replaceChildren(...runs.map((run, i) => new Option(
      "Run " + (runs.length - i) + " · " + new Date(run.approved_at * 1000).toLocaleString() + " · " + run.status,
      run.id)));
    picker.value = selected;
    byId("saved-runs").hidden = !runs.length;
  }

  if (picker) {
    picker.onchange = () => followRun(picker.value, runs.find(run => run.id === picker.value));
    window.addEventListener("conversation-opened", ({detail}) => {
      display++;
      runs = detail.runs;
      showRuns(runs[0]?.id);
      cancel.hidden = true;
      delete review.dataset.busy;
      if (runs.length) picker.onchange();
    });
  }

  async function followRun(id, saved) {
    const view = ++display;
    if (rerun) rerun.hidden = true;
    review.dataset.busy = "yes";
    review.disabled = approve.disabled = true;
    try {
      if (!id) id = (await api("approve", pending)).id;
      if (view !== display) return;
      window.workspaceHistory?.refresh();
      pending = null;
      resetReview();
      if (picker) byId("approval-info").open = false;
      byId("test-results").hidden = true;
      byId("comparison").replaceChildren();
      cancel.disabled = false;
      cancel.hidden = !!saved;
      cancel.onclick = async () => {
        cancel.disabled = true;
        try { await api("runs/" + id + "/cancel", {}); }
        catch (error) { cancel.disabled = false; failure(error); }
      };
      let state;
      do {
        try {
          state = await api(saved ? saved.url.slice(5) : "runs/" + id);
        } catch (error) {
          if (view !== display) return;
          if (error.status >= 400 && error.status < 500) throw error;
          feedback("Reconnecting to the current test…");
          await new Promise(resolve => setTimeout(resolve, 1000));
          continue;
        }
        if (view !== display) return;
        if (picker && state.proposal) {
          cancel.hidden = !state.can_cancel;
          const item = runs.find(run => run.id === id);
          if (!item) runs.unshift({id, approved_at: state.approved_at, status: state.status,
            url: "/api/conversations/" + profile.conversation + "/runs/" + id});
          else item.status = state.status;
          showRuns(id);
          showApproval(state);
        }
        if (["complete", "failed", "partial", "cancelled", "interrupted", "invalid"].includes(state.status)) break;
        if (accountSite || state.pairs.length > 1) showReport(state, id);
        if (state.status === "cancelling") feedback("Cancelling");
        else if (accountSite || state.pairs.length > 1) feedback("");
        else feedback(progressLabel(state.results[0], state.simulator + " · " + state.preset.label));
        await new Promise(resolve => setTimeout(resolve, 300));
      } while (true);
      feedback(state.error || (state.status === "cancelled" ? "Run cancelled" : ""), !!state.error);
      showReport(state, id);
      if (rerun && state.proposal) {
        rerun.disabled = rerun.hidden = false;
        rerun.onclick = () => reviewRerun(state, view);
      }
    } catch (error) {
      if (view === display) { resetReview(); failure(error); }
    }
    finally {
      if (view !== display) return;
      window.workspaceHistory?.storage();
      cancel.hidden = true;
      approve.disabled = false;
      delete review.dataset.busy;
      review.dispatchEvent(new Event("ready"));
    }
  }

  approve.onclick = () => { if (pending) followRun(); };
  if (!workspaceTab && (profile.active_run || profile.last_run)) followRun(profile.active_run || profile.last_run);
  initialize().catch(failure);
});

// Keep the model picker usable with or without Workspace chat.
function linkedModels(model, addModel, resetReview) {
  const chat = byId("chat-input");
  const link = byId("public-link");
  const names = byId("named-model");
  const update = byId("update-model");
  const review = byId("review-test");
  const choices = byId("checkpoint-list");
  const answer = byId("model-feedback");
  const controls = [names, update, link, chat, byId("check-model"), byId("send-chat"), byId("upload-model")];
  const catalog = profile.named_models;
  names.parentElement.hidden = !catalog.length;
  for (const name of catalog) names.add(new Option(name, name));
  if (!catalog.length) byId("model-options").querySelector("summary").textContent = "Enter a public link";
  if (!model.value) model.options[0].textContent = "Select a model above";
  model.after(update);

  function showUpdate() {
    update.hidden = !model.selectedOptions[0]?.dataset.linked;
  }

  function ready() {
    choices.replaceChildren();
    delete review.dataset.choosing;
    review.dispatchEvent(new Event("ready"));
  }

  function showCheckpoints(items) {
    byId("model-answer").hidden = false;
    review.dataset.choosing = "yes";
    review.disabled = true;
    answer.textContent = "Which checkpoint should we test?";
    for (const item of items) {
      const pick = document.createElement("button");
      pick.textContent = item.checkpoint + " · " + item.size.toLocaleString() + " bytes";
      pick.onclick = () => choose({choice: item.id});
      choices.append(pick);
    }
    const cancel = document.createElement("button");
    cancel.className = "secondary";
    cancel.textContent = "Cancel selection";
    cancel.onclick = () => choose({discard: items[0].id});
    choices.append(cancel);
  }

  async function choose(body) {
    const current = profile.conversation;
    resetReview();
    review.dataset.choosing = "yes";
    review.disabled = true;
    for (const control of controls) control.disabled = true;
    choices.replaceChildren();
    byId("model-answer").hidden = false;
    answer.classList.remove("error");
    answer.textContent = "Checking model metadata…";
    try {
      const result = await api("model-links", body);
      if (current !== profile.conversation) return;
      if (body.discard) {
        ready();
        byId("model-answer").hidden = true;
        return;
      }
      if (result.choices) return showCheckpoints(result.choices);
      if (body.update) {
        for (const option of [...model.options]) if (option.value === body.update) option.remove();
        for (const box of byId("pairings").querySelectorAll("input")) {
          if (box.dataset.model === body.update) box.dataset.model = result.model.id;
        }
      }
      addModel(result.model);
      model.dispatchEvent(new Event("change"));
      const pin = result.model.manifest;
      if (workspaceTab) byId("model-answer").hidden = true;
      else answer.textContent = [result.model.name, pin.checkpoint, "Revision " + pin.revision.slice(0, 12),
        pin.size.toLocaleString() + " bytes"].join(" · ");
      ready();
      if (profile.chat) window.dispatchEvent(new CustomEvent("workspace-upload", {detail: result.model}));
    } catch (error) {
      if (current !== profile.conversation) return;
      ready();
      answer.classList.add("error");
      answer.textContent = error.message;
    } finally {
      for (const control of controls) control.disabled = false;
    }
  }

  if (profile.checkpoints.length) showCheckpoints(profile.checkpoints);
  window.addEventListener("conversation-opened", ready);
  window.addEventListener("workspace-draft", showUpdate);
  model.addEventListener("change", showUpdate);
  showUpdate();
  if (profile.chat) {
    window.addEventListener("workspace-links", ({detail}) => {
      if (detail.choices) {
        choices.replaceChildren();
        showCheckpoints(detail.choices);
      }
      for (const item of detail.linked) {
        if (![...model.options].some(option => option.value === item.id)) addModel(item);
      }
      showUpdate();
    });
  } else {
    byId("workspace-chat").hidden = false;
    byId("chat-log").textContent = "Send a public Hugging Face or GitHub link" +
      (catalog.length ? " or a model name" : "") + ". Weights download only after approval.";
    chat.placeholder = catalog.length ? "Try " + catalog[0] : "Paste a public model link";
    chat.setAttribute("aria-label", "Choose a model by chat");
    byId("chat-form").onsubmit = event => {
      event.preventDefault();
      choose({message: chat.value.trim()});
      chat.value = "";
    };
  }
  byId("model-link-form").onsubmit = event => {
    event.preventDefault();
    choose({link: link.value.trim()});
    link.value = "";
  };
  names.onchange = () => {
    if (names.value) choose({name: names.value});
    names.value = "";
  };
  update.onclick = () => choose({update: model.value});
}
