// Only step-log data belongs here. Never advance the simulation or re-judge a run in the browser.
import { createViewer } from "./scene.js";

function node(tag, text, attrs = {}) {
  const element = document.createElement(tag);
  if (text != null) element.textContent = text;
  for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, value);
  return element;
}

function button(label, click) {
  const b = node("button", label, { type: "button" });
  b.addEventListener("click", click);
  return b;
}

function events(steps) {
  const fault = steps.find(s => s.violations.length);
  // Contact can break briefly while the jaws are closed. A release also needs an opening.
  const lost = steps.find((s, i) => s.workcell && !s.workcell.held && steps[i - 1]?.workcell.held);
  const release = steps.find((s, i) => s.workcell && !s.workcell.held && i &&
    s.workcell.jaw > steps[i - 1].workcell.jaw);
  const active = steps.find(s => s.active);
  const braking = steps.find(s => s.phase === "fallback");
  return [
    [fault, fault?.violations.join(", ")], [release, "Block released"],
    [lost !== release && lost, "Contact lost"], [active, "Scenario active"], [braking, "Braking"]
  ].filter(([step]) => step);
}

function taskResult(entry) {
  return entry.task_success === true ? "Task completed" :
    entry.task_success === false ? "Task missed" : "Task outcome unavailable";
}

function describe(step, baseline) {
  if (!step) return "No matching step";
  let state = "";
  if (step.workcell) state = step.workcell.held ? "Holding block" : "Block free";
  else state = step.q.map(v => v.toFixed(2)).join(", ") + " rad";
  if (!baseline) state += step.phase === "fallback" ? " · braking" :
    step.active === null ? " · activity unknown" : step.active ? " · active" : " · inactive";
  return "Step " + step.step + " · " + state;
}

class RobotReplay extends HTMLElement {
  init(traces, report) {
    this.traces = new Map();
    for (const entry of [report.baseline, ...report.scenarios]) {
      const motion = traces.get(entry.step_log);
      if (!motion?.steps.length) continue;
      const { steps } = motion;
      this.traces.set(entry.vulnerability, {
        entry, steps, target: motion.target, lengths: motion.link_lengths, events: events(steps),
        byNumber: new Map(steps.map(s => [s.step, s]))
      });
    }
    const items = [...this.traces.values()];
    const initial = items.find(t => t.entry.vulnerability !== "baseline" && t.entry.outcome !== "pass")
      || items.find(t => t.entry.vulnerability !== "baseline") || items[0];
    this.workcell = !!initial.steps[0].workcell;
    this.className = "live studio";
    this.picker = node("select", null, { "aria-label": "Compare scenario" });
    for (const name of this.traces.keys()) {
      this.picker.append(new Option(name === "baseline" ? "Clean baseline" : name, name));
    }
    this.picker.onchange = () => this.select(this.picker.value);
    const top = node("div", null, { class: "studio-bar" });
    top.append(node("b", "3D replay"), this.picker, button("Reset camera", () => this.viewer?.reset()));
    const subject = initial.lengths ? initial.lengths.length + "-link arm" : "Robot";
    this.canvas = node("canvas", null, { "aria-label": subject + " comparison. Drag to orbit and scroll to zoom." });
    const viewport = node("div", null, { class: "viewport" });
    this.labels = node("div", null, { class: "labels" });
    viewport.append(this.canvas, this.labels);
    this.legend = node("div", null, { class: "scene-key" });
    this.timeline = node("input", null, { type: "range", min: 0, step: 1, "aria-label": "Recorded step" });
    this.timeline.oninput = () => this.seek(Number(this.timeline.value));
    this.toggle = button("Play", () => this.playing ? this.stop() : this.play());
    this.speed = node("select", null, { "aria-label": "Playback speed" });
    for (const speed of [0.25, 0.5, 1, 2, 4]) this.speed.append(new Option(speed + "×", speed));
    this.speed.value = this.workcell ? "0.25" : "1";
    this.counter = node("output");
    const controls = node("div", null, { class: "transport" });
    controls.append(this.toggle, button("Replay", () => { this.seek(0); this.play(); }),
      this.timeline, this.counter, this.speed);
    this.evidence = node("div", null, { class: "evidence" });
    this.links = node("div", null, { class: "moments" });
    this.append(top, viewport, this.legend, controls, this.evidence, this.links);
    this.canvas.addEventListener("webglcontextlost", () => this.unavailable());
    // Start paused on the comparison that explains the result. Reading a report or
    // dismissing a New run dialog must not move the evidence underneath the user.
    const highlight = initial.events.find(([, text]) => text === "Block released") || initial.events[0];
    this.select(initial.entry.vulnerability, highlight ? initial.steps.indexOf(highlight[0]) : 0);
  }

  connectedCallback() {
    if (this.viewer || !this.canvas || this.failed) return;
    try {
      this.viewer = createViewer(this.canvas, this.workcell, this.current.lengths);
      this.draw();
    } catch {
      this.unavailable();
    }
  }

  unavailable() {
    this.failed = true;
    this.disconnectedCallback();
    this.canvas.hidden = true;
    this.legend.textContent = "3D unavailable. WebGL 2 is required. Step evidence and the report are still available.";
    this.querySelector(".studio-bar button").disabled = true;
  }

  disconnectedCallback() {
    this.stop();
    this.viewer?.dispose();
    this.viewer = null;
  }

  select(name, index = 0) {
    this.picker.value = name;
    this.current = this.traces.get(name);
    const clean = this.traces.get("baseline");
    const compare = clean && clean !== this.current;
    this.sides = compare ? [clean, this.current] : [this.current];
    this.labels.replaceChildren(...this.sides.map(({ entry }) => {
      const baseline = entry.vulnerability === "baseline";
      const label = node("div", null, { "data-side": baseline ? "clean" : "test" });
      label.append(node("b", baseline ? "Clean baseline" : entry.vulnerability),
        node("span", taskResult(entry) + " · " + entry.outcome), node("span"));
      return label;
    }));
    if (!this.failed) {
      const ghost = this.sides.some(t => t.steps.some(s => s.seen));
      this.legend.textContent = "Drag to orbit · Scroll to zoom · Green ring = target" +
        (this.current.lengths?.length > 2 ? " · Blue dot = tip projection" : "") +
        (ghost ? " · Gold dashes = perceived pose" : "") + (!clean ? " · No baseline pose data" : "");
    }
    const { steps } = this.current;
    const baselineRelease = compare && clean.events.find(([, text]) => text === "Block released");
    const jumps = this.current.events.slice();
    if (baselineRelease && this.current.byNumber.has(baselineRelease[0].step)) {
      jumps.push([this.current.byNumber.get(baselineRelease[0].step), "Baseline release"]);
    }
    jumps.sort(([a], [b]) => a.step - b.step);
    this.timeline.max = steps.length - 1;
    this.links.replaceChildren(...jumps.map(([s, text]) =>
      button(text + " · " + s.step, () => this.seek(steps.indexOf(s)))));
    this.seek(index);
  }

  review(entry) {
    const item = this.traces.get(entry.vulnerability);
    if (!item) return null;
    const point = item.events[0]?.[0] || item.steps[item.steps.length - 1];
    return button("Review step " + point.step, () => {
      this.select(entry.vulnerability, item.steps.indexOf(point));
      this.scrollIntoView({ block: "center" });
      this.timeline.focus({ preventScroll: true });
    });
  }

  seek(index) {
    this.stop();
    this.index = index;
    this.draw();
  }

  draw() {
    const { steps, events } = this.current;
    const step = steps[this.index];
    this.timeline.value = this.index;
    this.timeline.setAttribute("aria-valuetext", "Step " + step.step);
    this.counter.textContent = step.step + " / " + steps[steps.length - 1].step;
    const frames = this.sides.map(({ byNumber, target }, i) => {
      const sample = byNumber.get(step.step);
      const label = this.labels.children[i];
      label.lastChild.textContent = describe(sample, label.dataset.side === "clean");
      return [sample, target];
    });
    const facts = events.filter(([s]) => s === step).map(([, text]) => text);
    if (step.violations.length && !facts.includes(step.violations.join(", "))) facts.push(...step.violations);
    const first = this.current.entry.first_violation;
    if (first?.step === step.step && step.violations.includes(first.kind)) {
      const units = (step.workcell ? "m" : "rad") + (first.kind === "velocity" ? "/s" : "");
      const format = n => Number(n.toPrecision(5)) + " " + units;
      facts.push(format(first.value) + " · limit " + format(first.limit));
    }
    if (step.workcell) {
      const { block, target } = step.workcell;
      const offset = Math.hypot(block[0] - target[0], block[1] - target[1]);
      facts.push("Block center " + Math.round(offset * 1000) + " mm from target axis");
    } else if (step.seen) facts.push("Model saw " + step.seen.map(v => v.toFixed(2)).join(", ") + " rad");
    this.evidence.classList.toggle("violation", !!step.violations.length);
    this.evidence.textContent = "Step " + step.step + " · " + (facts.join(" · ") || "No violation recorded");
    try { this.viewer?.show(frames); } catch { this.unavailable(); }
  }

  play() {
    if (this.index === this.current.steps.length - 1) this.seek(0);
    this.playing = true;
    this.toggle.textContent = "Pause";
    // All supported scenes have 50 ms between commands. Start the brief release at quarter speed.
    const tick = () => {
      if (this.index >= this.current.steps.length - 1 || document.hidden) return this.stop();
      this.timer = setTimeout(() => {
        this.index++;
        this.draw();
        if (this.playing) tick();
      }, 50 / Number(this.speed.value));
    };
    tick();
  }

  stop() {
    clearTimeout(this.timer);
    this.playing = false;
    this.toggle.textContent = "Play";
  }
}

customElements.define("robot-replay", RobotReplay);
export function replay(traces, report) {
  const player = new RobotReplay();
  player.init(traces, report);
  return player;
}
