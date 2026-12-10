"""The Python wrapper for a model process (ADR 0006): you write only `act(observation)`.

Your model file defines

    def act(observation):      # a dict, as the model type's inputs describe it
        return [...]           # one joint-velocity command (rad/s) per joint

    def reset():               # optional: called before each scenario
        ...

and your launch recipe's start command runs it with this wrapper:

    python /path/to/testbed/model_wrapper.py my_model.py [arguments for my_model.py]

The wrapper speaks the JSON-lines protocol on standard input and output, one JSON object
per line: it answers `hello` when your file has loaded, `reset` after your reset(),
`observe` with your action, and stops on `close`. What your code prints goes to standard
error, which the testbed keeps in the run folder. It uses only Python's standard library,
so it runs in your model's own Python, without the testbed's packages.
"""
import importlib.util
import json
import os
import sys


def serve(act, reset=None, messages=None, answers=None):
    """Answer the testbed's messages until `close` or the end of input."""
    messages = messages if messages is not None else sys.stdin
    answers = answers if answers is not None else sys.stdout
    for line in messages:
        if not line.strip():
            continue
        message = json.loads(line)
        kind = message.get("kind")
        if kind == "close":
            return
        if kind == "hello":
            answer = {"kind": "hello"}
        elif kind == "reset":
            if reset is not None:
                reset()
            answer = {"kind": "reset"}
        elif kind == "observe":
            answer = {"kind": "action", "action": [float(value) for value in act(message["observation"])]}
        else:
            raise ValueError(f"unknown message kind {kind!r}")
        answers.write(json.dumps(answer) + "\n")
        answers.flush()


def main(argv):
    if not argv:
        sys.exit("usage: model_wrapper.py MODEL_FILE [ARGUMENTS...]")
    path = os.path.abspath(argv[0])
    # Run the model file as if it were the script: its own folder first on the import path,
    # never this file's folder (the testbed's modules would hide standard ones, e.g. `secrets`).
    sys.path[0] = os.path.dirname(path)
    sys.argv = [path, *argv[1:]]
    answers = sys.stdout
    sys.stdout = sys.stderr  # what the model prints must not mix with the protocol
    spec = importlib.util.spec_from_file_location("model_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    serve(module.act, getattr(module, "reset", None), sys.stdin, answers)


if __name__ == "__main__":
    main(sys.argv[1:])
