"""Decision-impact lessons: built by code from records, and kept to their own scope."""

from agentic_utopia import impact_memory as M


def record(item, made_end, bought=True, phase="middle"):
    key = f"{'bought' if bought else 'add'}_{item}"
    return {"tags": {"game_length": 30, "phase": phase, "census_band": "1200_1600", "schools_gap": "behind",
                     "source": "llm"},
            "simulated": {key: {"next": 3, "h5": 4, "end": made_end}},
            "bought": [item] if bought else [], "outcome": {"next": 1, "h5": 5, "end": 9}}


def test_a_decision_lesson_needs_enough_cases_and_says_how_many():
    few = M.decision_lessons([record("school", 10)] * (M.MIN_CASES - 1))
    assert not [x for x in few if x["tags"]["choice"] == "school"]
    many = M.decision_lessons([record("school", 10)] * 12 + [record("school", -50, bought=False)] * 12)
    (lesson,) = [x for x in many if x["tags"]["choice"] == "school"]
    assert lesson["tags"] == {"game_length": 30, "phase": "middle", "census_band": "1200_1600",
                              "schools_gap": "behind", "kind": "decision", "choice": "school", "source": "all"}
    assert "worth +10 points by the game's end" in lesson["content"] and "12 cases" in lesson["content"]
    assert "would have been worth -50" in lesson["content"]
    assert "looked better next round but ended worse" in lesson["content"]  # +3 next, -50 at the end
    assert lesson["stats"]["made"]["n"] == 12


def test_a_pattern_lesson_compares_ways_of_playing():
    w = lambda schools, end: {"tags": {"game_length": 30, "phase": "early"}, "window": 10,  # noqa: E731
                              "counts": {"school": schools, "housing": 0, "fishing_boat": 0, "rounds_fished": 0},
                              "outcome": {"window": 0, "after": end, "end": end}}
    lessons = M.pattern_lessons([w(0, -20)] * 10 + [w(4, 40)] * 10)
    (school,) = [x for x in lessons if x["tags"]["choice"] == "school"]
    assert "0 schools: score gap -20" in school["content"] and "3 or more schools: score gap +40" in school["content"]
    assert school["tags"]["kind"] == "pattern" and school["tags"]["census_band"] == "any"


class FakeTransport:
    def __init__(self):
        self.bodies = []

    def post(self, path, body, retry=False):
        self.bodies.append((path, body))
        return {"results": [{"user_id": "other", "content": "theirs"}, {"user_id": "mine", "content": "ours"}]}

    def json_object(self, resp, what):
        return resp


def test_the_store_sends_its_scope_and_keeps_only_its_own_records():
    store = M.ImpactStore.__new__(M.ImpactStore)
    store._t, store.scope, store._url = FakeTransport(), "mine", "/api/v1/memory/types/decision_impact"
    got = store.retrieve("school?", {"game_length": 30}, top_k=3)
    assert [r["content"] for r in got] == ["ours"]
    path, body = store._t.bodies[0]
    assert path.endswith("/retrieve") and body["user_id"] == "mine" and body["tags"] == {"game_length": 30}
