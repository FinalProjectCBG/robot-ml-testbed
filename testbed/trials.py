"""Matched normal and evaluation runs for one request."""
import json
from dataclasses import dataclass


# Model-type plugins supply the interpretation of matched observations.
TRIAL_JUDGES = {}


@dataclass
class Match:
    number: int
    scheduled_seed: object
    indices: dict


def _normal_settings(control):
    if control["environment"] != "libero":
        return control
    # Compare inputs with the adapter's defaults, without changing the saved options.
    from inspect import signature
    from .libero_env import LiberoEnv

    options = signature(LiberoEnv).bind(**control["environment_options"])
    options.apply_defaults()
    return dict(control, environment_options=options.arguments)


def apply_trial_seed(run, seed, environments):
    """Use the same seed precedence for the first-trial preview and every scheduled trial."""
    environment = environments.get(run["environment"], {})
    # Registered adapters list their options. Process adapters announce seed support in hello.
    if seed is not None and "seed" in environment.get("options", environment.get("capabilities", ())):
        run["environment_options"] = dict(run.get("environment_options", {}), seed=seed)
    return run


def schedule(baseline, configs, settings, environments):
    """Build one runtime batch and link every evaluation to its normal run."""
    batch, indexed, matches = [], [], {}
    for number in range(1, settings["trials"] + 1):
        seed = settings["seed"]
        if seed is not None:
            seed += number - 1

        def scheduled(config):
            run = dict(config, matched_trial=number, scheduled_seed=seed)
            return apply_trial_seed(run, seed, environments)

        def add(run):
            batch.append(run)
            return len(batch) - 1

        normal_run = scheduled(baseline)
        if not configs:
            add(normal_run)
            continue
        normals = []
        for record, config, overrides in configs:
            config = scheduled(config)
            control = dict(normal_run, environment=config["environment"],
                           environment_options=config.get("environment_options", {}))
            # Preserve JSON types, including true versus 1, even inside nested options.
            options = _normal_settings(control)["environment_options"]
            effective = (control["environment"], json.dumps(options, sort_keys=True))
            normal = next((i for spec, i in normals if effective == spec), None)
            if normal is None:
                normal = add(control)
                normals.append((effective, normal))
            index = add(config)
            indexed.append((index, (record, batch[index], overrides)))
            indices = {"model_normal": normal, "model_evaluation": index}
            if "reference" in config:
                # The same-input observer never drives the environment. Measure the
                # reference's own performance in two independent runs as well.
                model = config["reference"]["dut"]
                reference = dict(config, dut=model, name=f"{config['name']}-reference")
                reference.pop("reference")
                indices["reference_normal"] = add(dict(control, dut=model, name="baseline-reference"))
                indices["reference_evaluation"] = add(reference)
            matches[index] = Match(number, seed, indices)
    return batch, indexed, matches


def baseline_record(config, index, trace, settings):
    """The normal run is evidence even when none of the selected cases could run."""
    options = config.get("environment_options", {})
    first = next(iter(trace), {})
    seed = options.get("seed", 0 if config["environment"] == "libero" else None)
    uncontrolled = []
    if config["environment"] == "recording":
        uncontrolled.append("The recording has fixed frames. No trial seed can be applied.")
    elif seed is None:
        uncontrolled.append("No trial seed was recorded for this environment adapter.")
    return {
        "baseline_id": f"baseline-{index}",
        "trial": config["matched_trial"],
        "purpose": settings["purpose"],
        "environment": config["environment"],
        "environment_options": options,
        "instruction": first.get("instruction"),
        "time_step": first.get("time_step"),
        "initial_position": first.get("end_effector_position"),
        "initial_joint_positions": first.get("joint_positions"),
        "initial_held": first.get("held"),
        "scheduled_seed": config["scheduled_seed"],
        "seed": seed,
        "uncontrolled": uncontrolled,
    }


def trial_record(config, match, conditions, traces, settings):
    """One comparison, retaining task outcomes and the step log for each condition."""
    case = conditions["model_evaluation"]
    context = baseline_record(config, match.indices["model_normal"], traces["model_normal"], settings)
    mismatches = set()
    for name, cell in conditions.items():
        first = next(iter(traces[name]), {})
        cell.update(instruction=first.get("instruction"), initial_position=first.get("end_effector_position"),
                    initial_joint_positions=first.get("joint_positions"), initial_held=first.get("held"),
                    time_step=first.get("time_step"))
        for key in ("instruction", "initial_position", "initial_joint_positions", "initial_held", "time_step"):
            if key in ("initial_held", "initial_joint_positions") and context[key] is None and cell[key] is None:
                continue
            if cell[key] is None:
                context["uncontrolled"].append(f"{name} has no observed {key}.")
            elif context[key] is not None and cell[key] != context[key]:
                mismatches.add(key)
                context["uncontrolled"].append(f"{name} differs from the baseline in {key}.")
        for normal, observed in zip(traces["model_normal"], traces[name]):
            if (normal.get("phase") == observed.get("phase") == "model" and observed["step"] > 0
                    and normal.get("instruction") != observed.get("instruction")):
                mismatches.add("instruction")
                context["uncontrolled"].append(f"{name} differs in instruction at step {observed['step']}.")
                break
    trial = {
        **context,
        "id": f"{match.number}-{case['vulnerability']}",
        "vulnerability": case["vulnerability"],
        "family": case["family"],
        "papers": case["papers"],
        "conditions": conditions,
        "mismatches": sorted(mismatches),
        "errors": {name: cell["error"] for name, cell in conditions.items() if cell["outcome"] == "error"},
    }
    judge = TRIAL_JUDGES.get(settings["model_type"])
    if judge:
        trial["judgment"] = judge(config, trial, traces, settings)
    return trial
