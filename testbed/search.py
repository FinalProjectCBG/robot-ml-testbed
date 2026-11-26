"""Search scenario parameters for failures (ticket 16).

Both searches take a spec with a ``base`` scenario and ``parameters``: numeric
fields of the scenario addressed by a dotted ``path`` (list items by index, e.g.
``tests.0.offset.0``), each with a ``low`` and ``high`` bound, and ``integer: true``
for settings that must be whole numbers (samples are rounded). Both are seeded, and
their run budget is part of the spec.

- ``falsify``: cross-entropy search for the scenario with the lowest STL robustness
  (testbed.stl), in the spirit of robustness-guided falsification (Li et al., arXiv
  2601.03038, who used Nevergrad). Returns the best scenario, ready to replay.
- ``boundary_search``: RoboGate's two-stage method (A. Kim, arXiv 2603.22126).
  Stage 1 samples the space with Latin Hypercube sampling; each parameter's range is
  split into 10 bins, and bins with a 30-70% success rate mark its failure boundary.
  Stage 2 samples inside that boundary region. When no bin falls in 30-70%, the two
  bins around the steepest change in success rate are used instead (a fallback).
"""
import copy
import math
import random
from dataclasses import dataclass, field

from .runner import run_scenario

BINS = 10


@dataclass
class FalsificationResult:
    best_config: dict
    best_robustness: float
    runs: int
    history: list = field(default_factory=list)  # (parameter values, robustness) per run


@dataclass
class BoundaryResult:
    boundary: dict  # path -> (low, high) of the final boundary estimate, or None
    stage1_boundary: dict
    fallback_used: dict  # path -> True when no bin was in the 30-70% band
    runs: int
    samples: list = field(default_factory=list)  # (parameter values, success) per run


def _split(path):
    return [int(part) if part.isdigit() else part for part in path.split(".")]


def set_parameter(config, path, value):
    """A copy of `config` with the numeric field at `path` set to `value`."""
    config = copy.deepcopy(config)
    keys = _split(path)
    node = config
    try:
        for key in keys[:-1]:
            node = node[key]
        if not isinstance(node[keys[-1]], (int, float)) or isinstance(node[keys[-1]], bool):
            raise ValueError
        node[keys[-1]] = value
    except (KeyError, IndexError, TypeError, ValueError):
        raise ValueError(f"parameter path '{path}' does not name a number in the base scenario") from None
    return config


def _apply(base, parameters, values):
    config = base
    for parameter, value in zip(parameters, values):
        if parameter.get("integer"):
            value = int(round(value))
        config = set_parameter(config, parameter["path"], value)
    return config


def _validate(spec, budget_keys):
    if not isinstance(spec.get("base"), dict):
        raise ValueError("search spec needs a 'base' scenario")
    parameters = spec.get("parameters")
    if not isinstance(parameters, list) or not parameters:
        raise ValueError("search spec needs a non-empty 'parameters' list")
    for parameter in parameters:
        if not isinstance(parameter.get("path"), str):
            raise ValueError("every parameter needs a 'path'")
        low, high = parameter.get("low"), parameter.get("high")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (low, high)) or low >= high:
            raise ValueError(f"parameter '{parameter['path']}' needs numeric 'low' < 'high'")
        if not isinstance(parameter.get("integer", False), bool):
            raise ValueError(f"parameter '{parameter['path']}' field 'integer' must be true or false")
        set_parameter(spec["base"], parameter["path"], low)  # checks the path exists
    for key in budget_keys:
        value = spec.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ValueError(f"search spec '{key}' (budget) must be a positive integer")


def _robustness(record):
    value = record.stl_robustness
    return math.inf if value is None else value


def falsify(spec):
    """Cross-entropy search for the lowest-robustness scenario within `budget` runs."""
    _validate(spec, ["budget"])
    parameters, base, budget = spec["parameters"], spec["base"], spec["budget"]
    rng = random.Random(spec.get("seed", 0))
    lows = [p["low"] for p in parameters]
    highs = [p["high"] for p in parameters]
    means = [(lo + hi) / 2 for lo, hi in zip(lows, highs)]
    stds = [(hi - lo) / 2 for lo, hi in zip(lows, highs)]
    population = max(4, min(budget, spec.get("population", 10)))
    elite_share = 0.25

    best_config, best_value, history = None, math.inf, []
    while len(history) < budget:
        batch = []
        for _ in range(min(population, budget - len(history))):
            values = [min(hi, max(lo, rng.gauss(m, s))) for m, s, lo, hi in zip(means, stds, lows, highs)]
            config = _apply(base, parameters, values)
            value = _robustness(run_scenario(config))
            batch.append((value, values))
            history.append((values, value))
            if value < best_value or best_config is None:
                best_config, best_value = config, value
        elite = sorted(batch, key=lambda item: item[0])[: max(1, int(len(batch) * elite_share))]
        for i in range(len(parameters)):
            column = [values[i] for _, values in elite]
            means[i] = sum(column) / len(column)
            spread = math.sqrt(sum((v - means[i]) ** 2 for v in column) / len(column))
            stds[i] = max(spread, 0.01 * (highs[i] - lows[i]))
    return FalsificationResult(best_config, best_value, len(history), history)


def _latin_hypercube(rng, count, lows, highs):
    columns = []
    for lo, hi in zip(lows, highs):
        strata = list(range(count))
        rng.shuffle(strata)
        columns.append([lo + (hi - lo) * (s + rng.random()) / count for s in strata])
    return [list(row) for row in zip(*columns)]


def _boundary(samples, index, lo, hi):
    """(range, fallback_used) for one parameter from (values, success) samples."""
    width = (hi - lo) / BINS
    totals, wins = [0] * BINS, [0] * BINS
    for values, success in samples:
        value = values[index]
        if lo <= value <= hi:
            b = min(BINS - 1, int((value - lo) / width))
            totals[b] += 1
            wins[b] += success
    rates = [wins[b] / totals[b] if totals[b] else None for b in range(BINS)]
    band = [b for b, rate in enumerate(rates) if rate is not None and 0.3 <= rate <= 0.7]
    if band:
        return (lo + min(band) * width, lo + (max(band) + 1) * width), False
    known = [b for b, rate in enumerate(rates) if rate is not None]
    steps = [(abs(rates[b] - rates[a]), a, b) for a, b in zip(known, known[1:])]
    if not steps or max(steps)[0] == 0:
        return None, True
    _, a, b = max(steps)
    return (lo + a * width, lo + (b + 1) * width), True


def boundary_search(spec):
    """RoboGate-style two-stage search for each parameter's failure boundary."""
    _validate(spec, ["stage1", "stage2"])
    parameters, base = spec["parameters"], spec["base"]
    success_field = spec.get("success", "passed")
    if success_field not in ("passed", "task_success"):
        raise ValueError("search spec 'success' must be 'passed' or 'task_success'")
    rng = random.Random(spec.get("seed", 0))
    lows = [p["low"] for p in parameters]
    highs = [p["high"] for p in parameters]

    def run(points):
        return [(values, bool(getattr(run_scenario(_apply(base, parameters, values)), success_field)))
                for values in points]

    samples = run(_latin_hypercube(rng, spec["stage1"], lows, highs))
    stage1, fallback = {}, {}
    box_lows, box_highs = list(lows), list(highs)
    for i, parameter in enumerate(parameters):
        found, used_fallback = _boundary(samples, i, lows[i], highs[i])
        stage1[parameter["path"]] = found
        fallback[parameter["path"]] = used_fallback
        if found:
            box_lows[i], box_highs[i] = found

    samples += run(_latin_hypercube(rng, spec["stage2"], box_lows, box_highs))
    boundary = {}
    for i, parameter in enumerate(parameters):
        coarse = stage1[parameter["path"]]
        if coarse is None:
            boundary[parameter["path"]] = None
            continue
        refined, _ = _boundary(samples, i, coarse[0], coarse[1])
        boundary[parameter["path"]] = refined or coarse
    return BoundaryResult(boundary, stage1, fallback, len(samples), samples)
