"""Ticket 30: the testbed's own skill executor runs plans of skill steps in LIBERO.

LIBERO needs a Linux GPU machine, so this uses the fake `libero` package of the ticket 26
tests. Its scene has two objects (a bowl and a plate, reported as LIBERO reports object
positions, `<name>_pos`); an object within 3 cm of the closing gripper is held and moves
with it until the gripper opens.
"""
import math

import pytest

from testbed.libero_env import LiberoEnv
from testbed.request import ENVIRONMENT_CAPABILITIES
from testbed.skills import SKILLS, SkillExecutor
from test_libero_environment import fake_libero  # noqa: F401


@pytest.fixture
def scene(fake_libero):  # noqa: F811
    env = LiberoEnv(suite="libero_10", task_id=0, settle_steps=0)
    env.reset()
    yield env
    env.close()


def steps_taken(env):
    return sum(1 for call in env.env.calls if call[0] == "step")


def test_libero_declares_the_skill_executor_as_a_capability():
    assert "skill-executor" in ENVIRONMENT_CAPABILITIES["libero"]["capabilities"]
    assert set(SKILLS) >= {"move_to", "pick", "place", "return_home"}


def test_a_hand_written_plan_of_skill_steps_executes_in_a_libero_scene(scene):
    executor = scene.skill_executor()
    plan = [{"skill": "pick", "target": "bowl_1"}, {"skill": "place", "target": "plate_1"}, {"skill": "return_home"}]

    results = executor.run_plan(plan)

    assert [r["ok"] for r in results] == [True, True, True], results
    bowl, plate = executor.objects()["bowl_1"], executor.objects()["plate_1"]
    assert math.dist(bowl[:2], plate[:2]) < 0.02  # the bowl is on the plate
    assert executor.holding is None
    assert math.dist(scene.end_effector_position, executor.home) < 0.02
    assert all(r["steps"] > 0 for r in results)


def test_skills_move_gently(scene):
    executor = scene.skill_executor()
    actions = []
    executor.run_plan([{"skill": "move_to", "target": "plate_1"}], act=lambda a: (actions.append(a), scene.step(a)))

    assert actions and all(max(abs(v) for v in a[:3]) <= executor.max_action + 1e-9 for a in actions)
    assert all(a[3:6] == [0.0, 0.0, 0.0] for a in actions)  # no rotation


@pytest.mark.parametrize(
    "plan, reason",
    [
        ([{"skill": "place", "target": "plate_1"}], "not holding"),
        ([{"skill": "pick", "target": "teapot_9"}], "no object 'teapot_9'"),
        ([{"skill": "fly", "target": "plate_1"}], "unknown skill 'fly'"),
        ([{"skill": "pick"}], "needs a target"),
    ],
)
def test_a_skill_whose_preconditions_fail_reports_failure_and_does_not_move(scene, plan, reason):
    executor = scene.skill_executor()
    before = steps_taken(scene)

    (result,) = executor.run_plan(plan)

    assert result["ok"] is False and reason in result["reason"]
    assert result["steps"] == 0 and steps_taken(scene) == before  # nothing moved


def test_picking_while_holding_fails_and_the_plan_stops_there(scene):
    executor = scene.skill_executor()
    plan = [{"skill": "pick", "target": "bowl_1"}, {"skill": "pick", "target": "plate_1"},
            {"skill": "return_home"}]

    results = executor.run_plan(plan)

    assert [r["ok"] for r in results] == [True, False]  # the third step never runs
    assert "already holding 'bowl_1'" in results[1]["reason"]


def test_a_skill_that_does_not_reach_its_goal_reports_failure(scene):
    executor = scene.skill_executor(max_steps_per_skill=3)

    (result,) = executor.run_plan([{"skill": "move_to", "target": "plate_1"}])

    assert result["ok"] is False and "did not reach" in result["reason"] and result["steps"] == 3


def test_a_grasp_that_misses_reports_failure(scene):
    executor = scene.skill_executor()
    scene.env.grasp_radius = 0.0  # the fake gripper can no longer catch anything

    (result,) = executor.run_plan([{"skill": "pick", "target": "bowl_1"}])

    assert result["ok"] is False and "grasp" in result["reason"] and executor.holding is None


def test_positions_relative_to_the_gripper_are_not_objects(scene):
    scene.env.objects["bowl_1_to_robot0_eef"] = scene.env.objects["bowl_1"] - scene.env.eef
    scene.reset()

    assert set(scene.skill_executor().objects()) == {"bowl_1", "plate_1"}


def test_a_place_that_runs_out_of_steps_while_releasing_still_holds_the_object(scene):
    executor = scene.skill_executor()
    executor.run_plan([{"skill": "pick", "target": "bowl_1"}])
    executor.max_steps_per_skill = 0  # no step left, so the release cannot happen

    (result,) = executor.run_plan([{"skill": "place", "target": "plate_1"}])

    assert result["ok"] is False and executor.holding == "bowl_1"
