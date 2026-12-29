"""Resolve a task by name in its simulator's environment."""
from . import environments
from .plugin_presets import check_identity, check_options, definitions, presets
from .plugin_ui import RequestError
from .request import check_joint_task


def tasks(simulator):
    return [item for item in definitions("task") if item["simulator"] == simulator]


def requires_goal(preset):
    return "instruction" in preset["options"]


def task_catalog(selection):
    simulator, environment = selection.get("simulator"), selection.get("environment")
    if (set(selection) != {"simulator", "environment"} or not isinstance(simulator, str)
            or not isinstance(environment, str)):
        raise ValueError("Unknown environment")
    preset = presets(environments.load_environments(), None).get(simulator, {}).get(environment)
    if not preset:
        raise ValueError("Unknown environment")
    instruction = preset.get("instruction")
    label = instruction[0].upper() + instruction[1:] if instruction else "Simulator task"
    choices = [] if requires_goal(preset) else [{"id": "default", "label": label}]
    choices.extend({"id": item["id"], "label": item["label"]} for item in tasks(simulator)
                   if environment in item["environments"])
    return choices


class IncompatibleTask(ValueError):
    """A known task cannot be run with this environment."""


def reset_options(entry, item, preset):
    """One resolved set of options for the clean run and all attacks."""
    if item["success"]["kind"] == "joint-goal":
        count = preset.get("joint_count", 2)
        if len(item["success"]["goal"]) != count:
            raise IncompatibleTask(f'{preset["label"]} requires a goal for each of its {count} joints.')
    options = dict(preset["options"])
    initial = item["initial_conditions"]
    if not isinstance(initial, dict) or "instruction" in initial:
        raise ValueError("Use the task instruction field")
    check_options(entry, initial, preset["id"])
    for key, value in initial.items():
        if key in options and options[key] != value:
            raise IncompatibleTask("Task conflicts with the environment.")
        options[key] = value
    instruction = item["instruction"]
    if "instruction" in options and options["instruction"] != instruction:
        raise IncompatibleTask("The environment has a different instruction.")
    native = entry.get("task_instruction")
    if item["simulator"] == "mock-sim":
        native = "reach the target"
    if instruction != native or "instruction" in options:
        if "instruction" not in entry["options"] or item["success"]["kind"] != "joint-goal":
            raise IncompatibleTask("This simulator cannot use the supplied instruction.")
        options["instruction"] = instruction
    check_options(entry, options, preset["id"])
    return options


def check_task(item):
    fields = {"kind", "id", "label", "simulator", "environments", "instruction", "initial_conditions", "success"}
    if set(item) != fields or item["kind"] != "task":
        raise ValueError("Expected a task definition")
    check_identity(item)
    catalog = environments.load_environments()
    available = presets(catalog, None).get(item["simulator"])
    selected = item["environments"]
    if (not available or not isinstance(selected, list) or not selected
            or not all(isinstance(name, str) and name in available for name in selected)
            or len(set(selected)) != len(selected)):
        raise ValueError("Choose existing environments for this simulator")
    instruction = item["instruction"]
    if not isinstance(instruction, str) or not instruction.strip() or not instruction.isprintable():
        raise ValueError("Expected a robot instruction")
    entry = catalog[item["simulator"]]
    rule = item["success"]
    if rule != {"kind": "simulator"}:
        if (not isinstance(rule, dict) or rule.get("kind") != "joint-goal"
                or "joint-command" not in entry["capabilities"]):
            raise ValueError("Expected simulator success or a joint goal")
        check_joint_task({key: value for key, value in rule.items() if key != "kind"})
    for name in selected:
        reset_options(entry, item, available[name])
    if (item["id"] == "default" or item["label"].casefold() == "simulator task"
            or any(t["id"] == item["id"] or t["label"].casefold() == item["label"].casefold()
                   for t in tasks(item["simulator"]))):
        raise RequestError(409, "That task already exists.")


def one_run_task(details, simulator, environments, entry):
    if not isinstance(details, dict) or set(details) != {"instruction", "success"}:
        raise RequestError(400, "Provide an instruction and a measurable goal.")
    text, rule = details["instruction"], details["success"]
    if not isinstance(text, str) or not text.strip() or not text.isprintable():
        raise RequestError(400, "Provide a robot instruction.")
    if not isinstance(rule, dict) or rule.get("kind") != "joint-goal" or "joint-command" not in entry["capabilities"]:
        raise RequestError(400, "Choose a supported task or a simulator with a joint goal.")
    check_joint_task({key: value for key, value in rule.items() if key != "kind"})
    return {"kind": "one-run", "id": "@one-run", "label": "One-run task", "simulator": simulator,
            "environments": environments, "initial_conditions": {}, "instruction": text, "success": rule}


def matching_task(task, known, presets, entry):
    """Use an existing equivalent task only if its reset works in every requested environment."""
    for candidate in known:
        if (candidate["instruction"] != task["instruction"] or candidate["success"] != task["success"]
                or not set(task["environments"]) <= set(candidate["environments"])):
            continue
        try:
            for name in task["environments"]:
                reset_options(entry, candidate, presets[name])
        except IncompatibleTask:
            continue
        return candidate
    return task


def task_request(gate, preset, chosen):
    simulator = preset["simulator"]
    request = {"metadata": {"preset": preset}, "environment_options": {simulator: preset["options"]}}
    if "scene_sha256" in preset:
        request["scene"] = preset["id"]
    if chosen is None:
        if requires_goal(preset):
            raise IncompatibleTask(f"Choose a task with a goal for {preset['label']}.")
        return request
    if preset["id"] not in chosen["environments"]:
        raise IncompatibleTask("This task does not support this environment.")
    request["metadata"]["task_definition"] = chosen
    options = reset_options(gate.environments[simulator], chosen, preset)
    request["environment_options"][simulator] = options
    if "joint_names" in preset and "target" in options:
        request["metadata"]["preset"] = dict(preset, joint_target=options["target"])
    if chosen["success"]["kind"] == "joint-goal":
        request["task"] = {key: chosen["success"][key] for key in ("goal", "tolerance")}
    return request
