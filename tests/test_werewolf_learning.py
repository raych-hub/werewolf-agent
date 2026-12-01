import pytest

from agent.werewolf.memory import GameMemory
from agent.werewolf.model import VoteModel
from agent.werewolf.scoring import assess
from werewolf_sim.train import train


def test_beliefs_follow_visible_roles_and_remaining_counts():
    model = VoteModel({})
    memory = GameMemory(my_seat=0, role="seer", alive=set(range(12)), table_size=12,
                        seer_results={1: "wolf", 2: "villager"}, vote_model=model)
    assess(memory)
    assert model.role_beliefs[0]["seer"] == 1
    assert model.beliefs[1] == 1
    assert model.beliefs[2] == 0
    assert sum(model.beliefs.values()) == pytest.approx(memory.wolves_left)
    memory.role = "villager"
    memory.seer_results.clear()
    assess(memory)
    assert sum(p["seer"] for p in model.role_beliefs.values()) == pytest.approx(1)
    assert all(sum(p.values()) == pytest.approx(1) for p in model.role_beliefs.values())


def test_training_is_reproducible_and_records_outcomes():
    model = train(4, 19)
    assert model == train(4, 19)
    assert model["values"]
    for arms in model["values"].values():
        assert all(0 <= wins <= games for games, wins in arms.values())
