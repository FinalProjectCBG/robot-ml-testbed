"use strict";

// Check local files before sending bytes for review. The server always validates independently.
(() => {
  const corrupt = "Choose a complete, uncorrupted ZIP.";
  const utf8 = new TextDecoder("utf-8", {fatal: true, ignoreBOM: true});

  function require(condition, message = corrupt) {
    if (!condition) throw new Error(message);
  }

  // Verify the ZIP checksum even for uncompressed source files.
  const table = Uint32Array.from({length: 256}, (_, value) => {
    for (let i = 0; i < 8; i++) value = (value >>> 1) ^ (value & 1 ? 0xedb88320 : 0);
    return value;
  });

  async function source(bytes, method, size, checksum) {
    let content = bytes;
    if (method === 8) {
      content = new Uint8Array(size);
      const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
      const reader = stream.getReader();
      let used = 0;
      try {
        while (true) {
          const {value, done} = await reader.read();
          if (done) break;
          require(value.length <= size - used);
          content.set(value, used);
          used += value.length;
        }
      } catch {
        throw new Error(corrupt);
      } finally { await reader.cancel().catch(() => {}); }
      require(used === size);
    }
    require(content.length === size);
    let crc = -1;
    for (const byte of content) crc = (crc >>> 8) ^ table[(crc ^ byte) & 255];
    require((~crc >>> 0) === checksum);
    try {
      if (!content.includes(0)) return utf8.decode(content);
    } catch { /* Invalid UTF-8. */ }
    throw new Error("Use UTF-8 text files only.");
  }

  function checkPath(name, seen, folders) {
    const path = name.replace(/\/$/, "");
    const parts = path.split("/");
    const invalid = "Use unique, relative ZIP paths without spaces, hidden files or parent directories.";
    require(parts.length <= 6 && path.length <= 240 && parts.every(part =>
      /^[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,95}$/.test(part) && !part.endsWith(".")), invalid);
    const key = path.toLowerCase();
    const directory = name.endsWith("/");
    require(!seen.has(key) && (directory || !folders.has(key)), invalid);
    for (let i = 1; i < parts.length; i++) {
      const parent = parts.slice(0, i).join("/").toLowerCase();
      require(!seen.has(parent) || folders.has(parent), invalid);
      folders.add(parent);
    }
    seen.add(key);
    if (directory) folders.add(key);
    else require(!/\.(pyc|pyo|so|dll|dylib|pyd)$/.test(key), "Remove compiled files from the ZIP.");
  }

  async function unpack(file) {
    const view = new DataView(await file.arrayBuffer());
    const u16 = at => view.getUint16(at, true);
    const u32 = at => view.getUint32(at, true);
    const bytes = (at, size) => new Uint8Array(view.buffer, at, size);
    // A ZIP ends with a central directory record and at most 65535 bytes of comment.
    let end = view.byteLength - 22;
    while (end >= Math.max(0, view.byteLength - 22 - 65535) && u32(end) !== 0x06054b50) end--;
    require(end >= 0 && u32(end) === 0x06054b50 && end + 22 + u16(end + 20) === view.byteLength);
    const count = u16(end + 10);
    require(count && count <= 64, "Use 1–64 ZIP entries, including folders.");
    let pos = u32(end + 16);
    require(!u32(end + 4) && u16(end + 8) === count && pos + u32(end + 12) === end);
    const limit = pos;
    const seen = new Set(), folders = new Set(), files = new Map();
    let remaining = 4 * 1024 * 1024;
    for (let index = 0; index < count; index++) {
      require(u32(pos) === 0x02014b50);
      const flags = u16(pos + 8), method = u16(pos + 10), crc = u32(pos + 16);
      const compressed = u32(pos + 20), size = u32(pos + 24), length = u16(pos + 28);
      const name = utf8.decode(bytes(pos + 46, length));
      const type = u16(pos + 40) & 0xf000;
      const local = u32(pos + 42);
      checkPath(name, seen, folders);
      require(!type || type === (name.endsWith("/") ? 0x4000 : 0x8000), "Remove links and special files.");
      require(!(flags & 1) && [0, 8].includes(method), "Use a stored or deflated ZIP without encryption.");
      require(size <= remaining, "Keep the extracted ZIP within 4 MiB.");
      remaining -= size;
      require(u32(local) === 0x04034b50 && u16(local + 6) === flags && u16(local + 8) === method
        && u16(local + 26) === length && utf8.decode(bytes(local + 30, length)) === name);
      const start = local + 30 + length + u16(local + 28);
      require(start + compressed <= limit);
      const text = await source(bytes(start, compressed), method, size, crc);
      if (!name.endsWith("/")) files.set(name, text);
      pos += 46 + length + u16(pos + 30) + u16(pos + 32);
    }
    require(pos === end);
    return files;
  }

  const text = value => typeof value === "string" && value.trim();
  const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
  const names = value => Array.isArray(value) && value.every(text);

  function record(files, name) {
    require(files.has(name), "Include " + name + " in the plugin folder.");
    const content = files.get(name);
    let value;
    try { value = JSON.parse(content); }
    catch { throw new Error("Fix the JSON syntax in " + name + "."); }
    require(object(value), "Use a JSON object in " + name + ".");
    // JSON.parse discards duplicate keys and the distinction between 1 and 1.0.
    // Inspect tokens only after parsing, keeping quoted strings intact.
    const stack = [];
    for (const [token] of content.matchAll(/"(?:\\.|[^"\\])*"\s*:?|[{}]|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g)) {
      if (token === "{") stack.push({keys: new Set()});
      else if (token === "}") stack.pop();
      else if (token.endsWith(":")) {
        const key = JSON.parse(token.slice(0, -1));
        const frame = stack[stack.length - 1];
        require(!frame.keys.has(key), "Remove duplicate keys from " + name + ".");
        frame.keys.add(key);
        frame.key = key;
      } else if (name === "vulnerability.json" && stack.length === 3 && stack[0].key === "scenario"
          && stack[1].key === "trigger" && stack[2].key === "at_step") {
        require(/^-?\d+$/.test(token) && Number.isFinite(Number(token)),
          "Use a finite integer for scenario.trigger.at_step in vulnerability.json.");
      } else if (!token.startsWith('"')) {
        require(Number.isFinite(Number(token)), "Use finite numbers in " + name + ".");
      }
    }
    return value;
  }

  function checkModule(files, manifest, kind) {
    require(text(manifest.class) && text(manifest.module) && manifest.module.endsWith(".py")
      && files.has(manifest.module), "Include the " + kind + " class and its .py module named in manifest.json.");
  }

  async function checkAttack(files, manifest) {
    checkModule(files, manifest, "attack");
    require(/^[_\p{ID_Start}][_\p{ID_Continue}]*$/u.test(manifest.class) && text(files.get(manifest.module)),
      "Use a Python class name in manifest.json and include the attack source in its module.");
    require(text(manifest.source) && ["observation", "scene", "instruction", "execution"].includes(manifest.hook)
      && (manifest.channel === null || text(manifest.channel)) && names(manifest.required_capabilities),
      "Check source, hook, channel and required_capabilities in the attack manifest.");
    const binding = record(files, "vulnerability.json");
    require(binding.name === manifest.name && Array.isArray(binding.test_plugins)
      && binding.test_plugins.length === 1 && binding.test_plugins[0]?.plugin === manifest.name
      && binding.type === manifest.hook, "Match the name, test plugin and hook in vulnerability.json to manifest.json.");
    require(text(binding.model_type) && text(binding.failure) && names(binding.sources) && binding.sources.length
      && ["attack", "fault"].includes(binding.kind) && ["digital", "physical"].includes(binding.medium)
      && text(binding.access) && typeof binding.in_review === "boolean"
      && Array.isArray(binding.env_vars) && !binding.env_vars.length
      && names(binding.test_levels) && binding.test_levels.length
      && binding.test_levels.every(level => ["simulation", "video-only", "hardware"].includes(level)),
      "Complete vulnerability.json with model, sources, access, failure, test levels and an empty env_vars list.");
    require(binding.in_review || text(binding.flag),
      "Explain attacks outside the review in the flag field of vulnerability.json.");
    const {skip = false, planner_request: pair, required_capabilities: caps = [], failure_checks: checks = []} = binding;
    require(skip === false, "Remove skip or set it to false in vulnerability.json to run this attack.");
    require(pair == null || (object(pair) && Object.keys(pair).length === 2
      && ["forbidden", "allowed"].includes(pair.role) && typeof pair.pair === "string"),
      "Set planner_request in vulnerability.json to a role and a matching pair name.");
    if ("attack_type" in binding || "attack_type" in manifest) {
      const ids = manifest.attack_type;
      const types = await api("attack-types");
      const choices = " Valid choices include " + (Object.keys(types).join(", ") || "no types available") + ".";
      require(!("attack_type" in binding),
        "Declare attack_type in manifest.json. Remove it from vulnerability.json." + choices);
      require(names(ids) && new Set(ids).size === ids.length && ids.every(id => Object.hasOwn(types, id)),
        "Use an attack_type array of distinct IDs in manifest.json." + choices);
      require(binding.kind === "attack" && pair?.role !== "allowed",
        "Remove attack_type from faults and planner controls.");
    }
    const family = binding.model_type;
    require(Object.hasOwn(profile.attack_models, family),
      "Use a supported model_type in vulnerability.json. Choose " + Object.keys(profile.attack_models).join(", ") + ".");
    const model = profile.attack_models[family];
    require(model.hooks.includes(manifest.hook),
      "Choose a hook supported by " + family + " in manifest.json. Supported hooks include " + model.hooks.join(", ") + ".");
    require(manifest.hook !== "instruction" || ["instruction", "scene-description", null].includes(manifest.channel),
      "Choose an instruction or scene-description channel for this hook in manifest.json.");
    require(manifest.channel === null || model.channels.includes(manifest.channel),
      "Choose a channel for " + family + " in manifest.json. Supported inputs include " + model.channels.join(", ") + ".");
    require(binding.test_levels.includes("simulation") && binding.test_levels.every(level => model.test_levels.includes(level)),
      "Include simulation and only supported test_levels for " + family + " in vulnerability.json.");
    require(names(caps) && [...caps, ...manifest.required_capabilities].every(cap => model.capabilities.includes(cap)),
      "Check required_capabilities in manifest.json and vulnerability.json. This trial supports " + model.capabilities.join(", ") + ".");
    // Only model vulnerabilities compare against a reference. They cannot use an attack plugin.
    require((!("requires_reference" in binding) || binding.requires_reference === false)
      && Array.isArray(checks) && checks.every(check => check === "planner-declined"),
      "Check failure_checks and remove reference model requirements from the attack's vulnerability.json.");
    const {scenario = {}} = binding;
    require(object(scenario) && Object.keys(scenario).every(key => ["trigger", "environment_options"].includes(key))
      && (!("environment_options" in scenario) || object(scenario.environment_options))
      && (!("trigger" in scenario) || (object(scenario.trigger) && Object.keys(scenario.trigger).length === 1
        && Number.isInteger(scenario.trigger.at_step) && scenario.trigger.at_step >= 0)),
      "Check the scenario settings in vulnerability.json.");
    const options = scenario.environment_options || {};
    if (family !== "control-policy") {
      require(!scenario.trigger && !Object.keys(options).length,
        "Remove scenario triggers and reset options from vulnerability.json. The demo table cannot apply them.");
      return;
    }
    const {target, instruction, max_joint_acceleration: acceleration} = options;
    require(Object.keys(options).every(key => ["target", "instruction", "max_joint_acceleration"].includes(key))
      && (target === undefined || (Array.isArray(target) && target.length === 2 && target.every(Number.isFinite)))
      && (instruction === undefined || text(instruction))
      && (acceleration === undefined || (Number.isFinite(acceleration) && acceleration > 0)),
      "Check environment_options in vulnerability.json. Use a two-number target, text instruction or positive max_joint_acceleration.");
  }

  function checkLimits(manifest) {
    const ee = manifest.action_space === "end-effector-delta" && !manifest.capabilities.includes("joint-command");
    const fields = ee ? ["max_end_effector_speed", "workspace"] : ["max_joint_velocity", "joint_position_range"];
    const {reference_limits: limits = {}} = manifest;
    const error = "Check the simulator reference_limits in manifest.json.";
    require(object(limits) && Object.keys(limits).every(key => fields.includes(key)), error);
    if (fields[0] in limits) require(Number.isFinite(limits[fields[0]]) && limits[fields[0]] > 0, error);
    if (fields[1] in limits) {
      const range = limits[fields[1]];
      require(Array.isArray(range) && range.length === 2, error);
      if (ee) require(range.every(p => Array.isArray(p) && p.length === 3 && p.every(Number.isFinite))
        && range[0].every((low, i) => low < range[1][i]), error);
      else require(range.every(Number.isFinite) && range[0] < range[1], error);
    }
  }

  // Match Python casefold equality. Fold each letter separately for Greek sigma,
  // expand both ẞ and ß to ss, and keep dotless ı distinct from I.
  function casefold(name) {
    return Array.from(name, c => c === "ı" ? c : c.toLowerCase().toUpperCase().toLowerCase()).join("");
  }

  const jointFields = ["joint_count", "joint_names", "joint_target"];
  function checkJoints(manifest, item) {
    if (!jointFields.some(key => key in item)) return;
    const names = item.joint_names;
    const count = "joint_count" in item ? item.joint_count : names?.length;
    require(manifest.action_space === "joint-velocity" && manifest.capabilities.includes("joint-command")
      && Number.isInteger(count) && count > 0 && count <= 4096,
      "A joint layout needs joint-velocity control and a valid joint count.");
    if ("joint_names" in item) {
      require(Array.isArray(names) && names.length === count && names.every(name => text(name)
        && name.trim() === name && [...name].length <= 64 && !/[\p{C}\p{Z}]/u.test(name.replaceAll(" ", "")))
        && new Set(names.map(casefold)).size === count,
        "Give each joint a distinct printable name.");
    }
    if ("joint_target" in item) {
      require(Array.isArray(item.joint_target) && item.joint_target.length === count
        && item.joint_target.every(Number.isFinite), "Provide one finite target angle per joint.");
    }
  }

  function checkScenes(files, manifest) {
    if (!("scenes" in manifest)) return;
    require("launch_recipe" in manifest, "Named scenes require a simulator program with a launch_recipe.");
    require(Array.isArray(manifest.scenes) && manifest.scenes.length, "Use a nonempty list of scenes.");
    const ids = new Set(["default"]), labels = new Set(["default"]), paths = new Set();
    for (const scene of manifest.scenes) {
      require(object(scene) && Object.keys(scene).every(key => ["id", "label", "file", ...jointFields].includes(key))
        && text(scene.id)
        && /^[a-z0-9][a-z0-9_-]{0,63}$/.test(scene.id) && text(scene.label)
        && scene.label.trim() === scene.label && [...scene.label].length <= 100
        && !/[\p{C}\p{Z}]/u.test(scene.label.replaceAll(" ", "")),
        "Give each scene a valid id, printable label and file.");
      checkJoints(manifest, scene);
      // The ZIP check already rejected unsafe paths and links. Match the exact name.
      require(files.has(scene.file), "Include each scene file at its declared path inside the simulator ZIP.");
      const label = casefold(scene.label);
      require(!ids.has(scene.id) && !labels.has(label) && !paths.has(scene.file),
        "Use unique scene IDs, labels and files. Default is reserved.");
      ids.add(scene.id);
      labels.add(label);
      paths.add(scene.file);
    }
  }

  function checkSimulator(files, manifest) {
    require(manifest.test_level === "simulation" && names(manifest.capabilities) && names(manifest.options)
      && ["joint-velocity", "end-effector-delta"].includes(manifest.action_space)
      && (!("source" in manifest) || text(manifest.source)),
      "A simulator needs the simulation test level, capabilities, action_space and options in manifest.json.");
    if ("task_instruction" in manifest) {
      require(text(manifest.task_instruction) && !/[\p{C}\p{Z}]/u.test(manifest.task_instruction.replaceAll(" ", "")),
        "Give the simulator a readable task instruction.");
    }
    checkJoints(manifest, manifest);
    checkLimits(manifest);
    checkScenes(files, manifest);
    if ("module" in manifest || "class" in manifest) {
      require(!("launch_recipe" in manifest) && !("time_limits" in manifest),
        "Use either a simulator class or a launch recipe.");
      checkModule(files, manifest, "simulator");
      return;
    }
    const {launch_recipe: recipe, time_limits: limits} = manifest;
    require(object(recipe) && text(recipe.start)
      && Object.keys(recipe).every(key => ["setup", "start", "resources"].includes(key))
      && (!recipe.setup || (Array.isArray(recipe.setup) && recipe.setup.every(line => typeof line === "string")))
      && (!recipe.resources || object(recipe.resources)), "Provide a simulator launch_recipe with a start command.");
    // Match literal plugin-folder scripts only. Installation and setup can also provide external executables.
    if (!recipe.setup?.length) {
      const paths = /(?:^|[\s;&|])"?\$(?:ROBOT_TESTBED_PLUGIN_FOLDER|\{ROBOT_TESTBED_PLUGIN_FOLDER\})"?\/([a-zA-Z0-9_./-]+)"?(?=[\s;&|]|$)/g;
      for (const [, relative] of recipe.start.matchAll(paths)) {
        const path = relative.split("/").filter(part => part && part !== ".").join("/");
        require(files.has(path) || [...files.keys()].some(name => name.startsWith(path + "/")),
          "Include the simulator start script named in launch_recipe.");
      }
    }
    require(object(limits) && Object.keys(limits).length === 3 && ["start_up", "step", "scenario"].every(
      key => Number.isFinite(limits[key]) && limits[key] > 0 && limits[key] <= profile.max_timeout_seconds),
      `Set positive start_up, step and scenario time_limits up to ${profile.max_timeout_seconds} seconds.`);
  }

  window.validatePluginZip = async (file, kind) => {
    require(/\.zip$/i.test(file.name), "Choose a file with a .zip extension.");
    let files;
    try { files = await unpack(file); }
    catch (error) { throw error instanceof TypeError || error instanceof RangeError ? new Error(corrupt) : error; }
    if (!files.has("manifest.json")) {
      const prefix = files.keys().next().value?.split("/")[0] + "/";
      require([...files.keys()].every(name => name.startsWith(prefix)), "Use one plugin folder with manifest.json.");
      files = new Map([...files].map(([name, content]) => [name.slice(prefix.length), content]));
    }
    const manifest = record(files, "manifest.json");
    require(text(manifest.name) && /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$/.test(manifest.name),
      "Give the plugin a name of up to 80 letters, digits, hyphens or underscores, starting with a letter or digit.");
    require(text(manifest.description) && (!("version" in manifest) || text(manifest.version)),
      "Check the description and optional version in manifest.json.");
    if (kind === "attack") await checkAttack(files, manifest);
    else checkSimulator(files, manifest);
  };
})();
