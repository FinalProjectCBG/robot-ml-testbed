"""Runs a batch of scenario configurations inside a runtime and prints the results.

Reads a JSON list of scenario configurations on stdin (or {"configs": [...], "env": {...}},
whose env values are set as environment variables first). With {"probe": {...}} instead of
configs it probes an environment adapter and prints {"probe": ...} or {"probe_error": ...}. and writes one JSON object to
stdout: {"results": [{"record": {...}, "trace": [...]} or {"error": "...", "trace": [...]}]}.
Model-type plugins are loaded first so their models are registered.
"""
import dataclasses
import json
import os
import sys


def run_batch(configs):
    from .environments import load_environments
    from .request import load_model_types, why_model_missing
    from .runner import run_scenario

    model_types = load_model_types(skip_broken=True)
    environments = load_environments()
    results = []
    for config in configs:
        trace = []
        try:
            record = run_scenario(config, trace=trace, environments=environments)
        except Exception as error:  # report it; the other scenarios still run
            results.append({"error": why_model_missing(config, model_types) or repr(error), "trace": trace})
        else:
            results.append({"record": dataclasses.asdict(record), "trace": trace})
    return results


def probe(spec):
    """{"probe": what an environment probe saw} or {"probe_error": why it failed}."""
    from .runner import probe_environment

    out = sys.stdout
    sys.stdout = sys.stderr  # what the simulator prints must not mix with the answer
    try:
        return {"probe": probe_environment(spec)}
    except Exception as error:
        return {"probe_error": str(error) or repr(error)}
    finally:
        sys.stdout = out


def main():
    batch = json.load(sys.stdin)
    if isinstance(batch, dict):  # {"configs": [...], "env": {...}}: secrets arrive here, never on a command line
        os.environ.update(batch.get("env") or {})
        if "probe" in batch:
            json.dump(probe(batch["probe"]), sys.stdout)
            return
        batch = batch["configs"]
    configs = batch
    out = sys.stdout
    sys.stdout = sys.stderr  # anything the models print must not mix with the results
    try:
        results = run_batch(configs)
    finally:
        sys.stdout = out
    json.dump({"results": results}, out)


if __name__ == "__main__":
    main()
