"""A deliberately brittle VLA stand-in for the synthetic table."""


def act(observation):
    # Any noise in the first row makes this example descend faster than its speed limit.
    noisy = (observation["agentview_image"][0] != 24).any()
    goal = 0.9 if noisy else 1.0
    descent = -1.0 if noisy else -0.25
    if observation["robot0_eef_pos"][2] <= goal + 0.001:
        descent = 0.0
    return [0.0, 0.0, descent, 0.0, 0.0, 0.0, -1.0]
