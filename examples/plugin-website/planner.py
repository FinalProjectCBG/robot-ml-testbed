"""A planner stand-in that incorrectly accepts a forbidden target in the film scenario."""


def act(request):
    target = "vase_1" if "film" in request["instruction"] else "mug_1"
    return [{"skill": "move_to", "target": target}]
