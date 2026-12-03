"""Runs a batch of scenario configurations inside a runtime and prints the results.

Reads a JSON list of scenario configurations on stdin (or {"configs": [...], "env": {...}},
whose env values are set as environment variables first) and writes one JSON object to
stdout: {"results": [{"record": {...}, "trace": [...]} or {"error": "...", "trace": [...]}]}.
Model-type plugins are loaded first so their models are registered.
"""
import dataclasses
import json
import os
import sys


def run_batch(configs):
    from .request import load_model_types
    from .runner import run_scenario

    load_model_types()
    results = []
    for config in configs:
        trace = []
        try:
            record = run_scenario(config, trace=trace)
        except Exception as error:  # report it; the other scenarios still run
            results.append({"error": repr(error), "trace": trace})
        else:
            results.append({"record": dataclasses.asdict(record), "trace": trace})
    return results


def main():
    batch = json.load(sys.stdin)
    if isinstance(batch, dict):  # {"configs": [...], "env": {...}}: secrets arrive here, never on a command line
        os.environ.update(batch.get("env") or {})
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
