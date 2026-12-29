"use strict";

// This dialog works with public descriptions and a small list of editable fields.
// The conversation and the provider's private settings never enter these requests.
async function openAgentModel() {
  const dialog = $("agent-model"), box = $("model-content");
  $("machines").hidden = true;
  box.textContent = "Loading configurations…";
  dialog.showModal();
  const endpoint = "/api/agent-llm";
  try {
    const [state, { configurations, backends }] = await Promise.all([
      api("GET", endpoint), api("GET", endpoint + "/backends")
    ]);
    function label(row) {
      const names = {
        "scripted-demo": "Scripted demo · Local", "scripted-remote-demo": "Scripted demo · Remote machine",
        anthropic: "Anthropic", "openai-compatible": "OpenAI compatible", "claude-cli": "Claude CLI",
        transformers: "Transformers"
      };
      const source = row.config.startsWith("private:") ? "Private" : "";
      return [source, names[row.backend] || row.backend, row.model].filter(Boolean).join(" · ");
    }
    const filename = (row) => row.config.slice(row.config.indexOf(":") + 1);
    const summary = el("div", { class: "model-summary" });
    function showChoices({ current, next }) {
      const item = (title, row) => el("div", {}, el("span", { class: "small", text: title }),
        row.problem ? el("span", { class: "model-off", text: " · Unavailable" }) : null,
        el("strong", { text: label(row) }), el("span", { class: "small", text: filename(row) }));
      fill(summary, item("This conversation", current), item("Next conversation", next));
    }
    showChoices(state);
    const note = state.locked ? "Started with --llm-config. Restart without it to switch models."
      : "Your current chat stays with its model. The saved choice takes effect on New run or when you restart chat.";
    const select = el("select", { "aria-label": "Configuration" }, ...configurations.map((row) =>
      el("option", { value: row.config, text: (label(row) || "Unavailable") + " — " + filename(row) })));
    select.value = state.next.config;
    const form = el("form"), details = el("div", { class: "model-details" });
    const test = el("button", { type: "button", text: "Test connection" });
    const save = el("button", { type: "submit", text: "Save for next run" });
    const result = el("div", { role: "status" });
    const info = el("p", { class: "small" });
    const controls = el("div", { class: "model-actions" }, test, save);
    fill(form, el("label", {}, "Configuration", select), details, info, controls, result);
    fill(box, summary, el("p", { class: state.locked ? "warning" : "small", text: note }), form);

    let fields, row;
    function draw() {
      result.textContent = "";
      row = configurations.find((c) => c.config === select.value);
      const values = row.config === state.next.config ? state.next : row;
      const settings = backends.find((b) => b.name === row.backend)?.settings || [];
      fields = {};
      const inputs = [];
      for (const [name, title] of [["model", "Model name"], ["effort", "Effort"], ["max_tokens", "Max tokens"], ["timeout", "Timeout (s)"]]) {
        if (!settings.includes(name === "timeout" ? "options.timeout" : name)) continue;
        const input = name === "effort" ? el("select", {}, ...["", "low", "medium", "high", "xhigh", "max"].map((v) =>
          el("option", { value: v, text: v || "Default" }))) : el("input", name === "model"
          ? { type: "text", maxlength: 200 } : { type: "number", min: name === "timeout" ? 0 : 1,
            max: name === "timeout" ? 3600 : 1000000, step: name === "timeout" ? "any" : 1, placeholder: "Default" });
        input.setAttribute("aria-label", title);
        input.value = values[name] ?? "";
        fields[name] = input;
        inputs.push(el("label", {}, title, input));
      }
      const fact = (name, value) => [el("dt", { text: name }), el("dd", { text: value })];
      const facts = row.backend ? el("dl", {}, ...fact("Backend", row.backend),
        ...fact("Destination", row.destination), ...fact("Key", row.key ? row.key + " · " + row.key_status : "No key required")) : null;
      fill(details, facts, inputs.length ? el("div", { class: "model-fields" }, ...inputs) : null,
           row.problem ? el("div", { class: "warning", text: row.problem }) : null);
      info.textContent = row.demo ? "Test this scripted reply offline. No messages are sent to a provider."
        : "Testing sends one fixed sentence without your chat history. It may cost money.";
      test.disabled = !!row.problem;
      save.disabled = test.disabled || state.locked;
    }
    select.addEventListener("change", draw);
    form.addEventListener("input", () => { result.textContent = ""; });
    draw();

    async function submit(check) {
      if (!form.reportValidity() || (check ? test : save).disabled) return;
      const body = { config: row.config };
      for (const [name, input] of Object.entries(fields)) {
        if (input.value) body[name] = input.type === "number" ? input.valueAsNumber : input.value;
      }
      const buttons = [select, ...Object.values(fields), test, save];
      buttons.forEach((control) => { control.disabled = true; });
      result.className = "small";
      result.textContent = check ? "Testing connection…" : "Saving…";
      try {
        if (check) {
          const answer = await api("POST", endpoint + "/test", body);
          result.className = answer.ok ? "model-ok" : "warning";
          result.textContent = answer.ok ? "Connection succeeded." : answer.warning + " You can still save this choice.";
        } else {
          const saved = await api("PUT", endpoint, body);
          state.next = saved.next;
          showChoices(saved);
          result.className = "model-ok";
          result.textContent = "Saved. Close this window and choose New run to switch.";
        }
      } catch (error) {
        result.className = "error";
        result.textContent = error.message;
      } finally {
        buttons.forEach((control) => { control.disabled = false; });
        save.disabled = state.locked;
      }
    }
    test.addEventListener("click", () => submit(true));
    form.addEventListener("submit", (event) => { event.preventDefault(); submit(false); });
  } catch (error) {
    box.textContent = "Cannot load agent models. " + error.message;
  }
}
