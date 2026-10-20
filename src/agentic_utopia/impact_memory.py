"""Decision-impact lessons: the extracted records (impact.py) turned into memory (PLAN.md section 11).

A lesson is one short text with the situation it applies to, computed by code from
every logged game, never written by a model:

- **decision** lessons: in one situation (game length, phase, census band, schools
  against the opponent), what one purchase was worth (simulated: next round, 5
  rounds, the end; for purchases made, and for one more than was made) and what
  followed rounds that made it against rounds that didn't (measured), with the
  number of cases behind each;
- **pattern** lessons: what a run of decisions over 10 rounds (5 in 10-round games)
  was followed by, by game length and phase.

Lessons are kept in agent_memory/decision-impact/lessons.jsonl and in Agent Engine as
the custom memory type ``decision_impact`` (agentengine-memory/project-config.yaml),
whose tags are the situation, so an agent retrieves the lessons for the situation it
is in by exact filters. Only cells with at least MIN_CASES cases become lessons.
"""

from __future__ import annotations

import json
import statistics as st
from collections import defaultdict
from pathlib import Path

from .config import PROJECT_ROOT
from .impact import ITEMS

FOLDER = PROJECT_ROOT / "agent_memory" / "decision-impact"
MIN_CASES = 10
NAMES = {"housing": "a house", "school": "a school", "factory": "a factory", "crops": "a crop",
         "fishing_boat": "a fishing boat", "hospital": "a hospital"}
CENSUS = {"under_1200": "census under 1,200", "1200_1600": "census 1,200 to 1,600", "over_1600": "census over 1,600"}
SCHOOLS = {"behind": "fewer schools than the opponent", "level": "as many schools as the opponent",
           "ahead": "more schools than the opponent"}


def _mean(xs) -> float:
    return st.mean(xs) if xs else 0.0


def _pts(x: float) -> str:
    return f"{x:+.0f}" if abs(x) >= 1 else f"{x:+.1f}"


def situation_text(tags: dict) -> str:
    parts = [f"{tags['game_length']}-round game, {tags['phase']} rounds"]
    if tags.get("census_band", "any") != "any":
        parts.append(CENSUS[tags["census_band"]])
    if tags.get("schools_gap", "any") != "any":
        parts.append(SCHOOLS[tags["schools_gap"]])
    return ", ".join(parts)


def load(folder: Path = FOLDER) -> tuple[list[dict], list[dict]]:
    read = lambda name: [json.loads(x) for x in (folder / name).read_text().splitlines() if x.strip()]  # noqa: E731
    return read("decisions.jsonl"), read("patterns.jsonl")


def decision_lessons(decisions: list[dict]) -> list[dict]:
    cells: dict[tuple, dict] = defaultdict(lambda: {"made": [], "more": [], "yes": [], "no": []})
    for d in decisions:
        t = d["tags"]
        sit = (t["game_length"], t["phase"], t["census_band"], t["schools_gap"])
        for key, v in d["simulated"].items():
            kind, item = key.split("_", 1)
            cells[sit + (item,)]["made" if kind == "bought" else "more"].append(v)
        for item in ITEMS:
            cells[sit + (item,)]["yes" if item in d["bought"] else "no"].append(d["outcome"])
    out = []
    for (gl, ph, cb, sg, item), c in cells.items():
        made, more, yes, no = c["made"], c["more"], c["yes"], c["no"]
        if len(made) < MIN_CASES and len(more) < MIN_CASES:
            continue
        tags = {"game_length": gl, "phase": ph, "census_band": cb, "schools_gap": sg, "kind": "decision",
                "choice": item, "source": "all"}
        bits, stats = [], {}
        if len(made) >= MIN_CASES:
            m = {h: _mean([v[h] for v in made]) for h in ("next", "h5", "end")}
            flips = sum(v["next"] * v["end"] < 0 for v in made) / len(made)
            bits.append(f"buying {NAMES[item]} was worth {_pts(m['end'])} points by the game's end "
                        f"({_pts(m['next'])} the next round, {_pts(m['h5'])} over 5 rounds; {len(made)} cases)")
            stats["made"] = {**m, "n": len(made), "flips": round(flips, 2)}
        if len(more) >= MIN_CASES:
            m = {h: _mean([v[h] for v in more]) for h in ("next", "h5", "end")}
            flips = sum(v["next"] * v["end"] < 0 for v in more) / len(more)
            bits.append(f"one more than was bought, when affordable, would have been worth {_pts(m['end'])} by the "
                        f"end ({_pts(m['next'])} the next round; {len(more)} cases"
                        + (f"; it looked better next round but ended worse, or the reverse, in {flips:.0%}"
                           if flips >= 0.25 else "") + ")")
            stats["more"] = {**m, "n": len(more), "flips": round(flips, 2)}
        if len(yes) >= 5 and len(no) >= 5:
            h5 = _mean([o["h5"] for o in yes]) - _mean([o["h5"] for o in no])
            bits.append(f"measured, rounds that bought one were followed by a score gap {_pts(h5)} over the next "
                        f"5 rounds against rounds that didn't ({len(yes)} against {len(no)})")
            stats["measured_h5"] = round(h5, 1)
        text = f"{situation_text(tags)}: " + "; ".join(bits) + "."
        out.append({"tags": tags, "content": text[0].upper() + text[1:], "stats": stats})
    return out


BANDS = {"school": ((0, 0), (1, 2), (3, 99)), "housing": ((0, 0), (1, 1), (2, 99)),
         "fishing_boat": ((0, 1), (2, 99)), "rounds_fished": ((0, 0), (1, 4), (5, 99))}
LABELS = {"school": ("school", "schools"), "housing": ("house", "houses"),
          "fishing_boat": ("boat bought", "boats bought"), "rounds_fished": ("round fished", "rounds fished")}


def pattern_lessons(windows: list[dict]) -> list[dict]:
    out = []
    groups = defaultdict(list)
    for w in windows:
        groups[(w["tags"]["game_length"], w["tags"]["phase"], w["window"])].append(w)
    for (gl, ph, wlen), ws in groups.items():
        for feature, bands in BANDS.items():
            parts, stats = [], {}
            for lo, hi in bands:
                sel = [w for w in ws if lo <= w["counts"][feature] <= hi]
                if len(sel) < MIN_CASES:
                    continue
                rng = f"{lo}" if lo == hi else f"{lo} or more" if hi == 99 else f"{lo} to {hi}"
                name = LABELS[feature][0 if (lo, hi) == (1, 1) else 1]
                end = _mean([w["outcome"]["end"] for w in sel])
                after = _mean([w["outcome"]["after"] for w in sel])
                parts.append(f"{rng} {name}: score gap {_pts(end)} from then to the end"
                             + (f" ({_pts(after)} over the {wlen} rounds after)" if ph != "late" else "")
                             + f", {len(sel)} cases")
                stats[rng] = {"end": round(end, 1), "after": round(after, 1), "n": len(sel)}
            if len(parts) < 2:  # a lesson compares at least two ways of playing
                continue
            tags = {"game_length": gl, "phase": ph, "census_band": "any", "schools_gap": "any", "kind": "pattern",
                    "choice": feature, "source": "all"}
            text = (f"{situation_text(tags)}, over {wlen} rounds from then (measured, every player's games; it "
                    f"includes how well each game was already going): " + "; ".join(parts) + ".")
            out.append({"tags": tags, "content": text[0].upper() + text[1:], "stats": stats})
    return out


def build(folder: Path = FOLDER) -> list[dict]:
    decisions, windows = load(folder)
    lessons = decision_lessons(decisions) + pattern_lessons(windows)
    with (folder / "lessons.jsonl").open("w") as f:
        f.writelines(json.dumps(x) + "\n" for x in lessons)
    return lessons


# -- Agent Engine --------------------------------------------------------------------------

TYPE = "decision_impact"


#: The situations to look in, nearest first: exactly this one, then without the census
#: band (schools against the opponent matter more for what a purchase is worth), then
#: without schools, then only the game length and phase.
FALLBACKS = (("game_length", "phase", "census_band", "schools_gap"), ("game_length", "phase", "schools_gap"),
             ("game_length", "phase", "census_band"), ("game_length", "phase"))


def _one_per_choice(lessons: list[dict], exact: bool) -> list[dict]:
    """The best-ranked lesson for each choice, marked with whether it is for exactly this situation."""
    seen, out = set(), []
    for x in lessons:
        if x["tags"]["choice"] in seen:
            continue
        seen.add(x["tags"]["choice"])
        out.append({**x, "exact": exact})
    return out


class ImpactStore:
    """The lessons in Agent Engine (local stack). Saves and retrieves through the SDK's
    transport with ``user_id`` in the body: the SDK's ``save``/``retrieve`` leave it out
    for custom types, and locally nothing adds it (agentengine-memory/README.md)."""

    def __init__(self, base_url: str, scope: str = "decision-impact-v1") -> None:
        from agent_engine_sdk_memory import Memory
        from agent_engine_sdk_memory import _direct_crud as dc

        client = Memory(base_url=base_url)._require_client()
        self._t, self.scope = client._t, scope
        self._url = f"{client._base}{dc._TYPES_SUFFIX}/{TYPE}"

    def _post(self, path: str, body: dict) -> dict:
        resp = self._t.post(path, {**body, "user_id": self.scope}, retry=False)
        return self._t.json_object(resp, f"{TYPE} request")

    def save(self, lesson: dict) -> str:
        return self._post(self._url, {"content": lesson["content"], "tags": lesson["tags"],
                                      "contextual_metadata": {"stats": lesson["stats"]}})["id"]

    def retrieve(self, query: str, tags: dict, top_k: int = 5) -> list[dict]:
        # Locally, custom-type retrieval isn't scoped by user_id (checked 2026-10-20: an empty
        # scope saw every record), so ask for more and keep this scope's own.
        got = self._post(f"{self._url}/retrieve", {"query": query, "tags": tags, "top_k": min(100, top_k * 4)})
        return [r for r in got["results"] if r.get("user_id") == self.scope][:top_k]

    def for_situation(self, tags: dict, query: str, top_k: int = 4) -> list[dict]:
        """Lessons for a situation: decisions for exactly this situation (or the nearest one
        that has lessons, marked), then patterns for this game length and phase."""
        found, exact = [], True
        for keys in FALLBACKS:
            found = self.retrieve(query, {**{k: tags[k] for k in keys}, "kind": "decision"}, top_k * 3)
            if found:
                exact = keys == FALLBACKS[0]
                break
        found = _one_per_choice(found, exact)[:top_k]
        return found + self.retrieve(query, {"game_length": tags["game_length"], "phase": tags["phase"],
                                             "kind": "pattern"}, 2)


# -- what an agent sees ---------------------------------------------------------------------

def situation_tags(game_length: int, rnd: int, census: float, my_schools: int, their_schools: int) -> dict:
    """The decision_impact tags for a round's situation. Lessons exist for 10- and 30-round
    games, so other lengths use the nearer one; the phase is the round's share of the game."""
    from .impact import census_band, phase_of, schools_gap

    return {"game_length": 10 if game_length <= 20 else 30, "phase": phase_of(rnd, game_length),
            "census_band": census_band(census), "schools_gap": schools_gap(my_schools, their_schools)}


class FileLessons:
    """The lessons from lessons.jsonl, chosen by the same exact filters as the Agent Engine
    store, then ranked by code: lessons about the purchases in question first."""

    def __init__(self, path: Path = FOLDER / "lessons.jsonl") -> None:
        self.lessons = [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []

    def _match(self, tags: dict, kind: str) -> list[dict]:
        return [x for x in self.lessons if x["tags"]["kind"] == kind
                and all(x["tags"].get(k) == v for k, v in tags.items())]

    def for_situation(self, tags: dict, query: str, top_k: int = 4) -> list[dict]:
        found, exact = [], True
        for keys in FALLBACKS:
            found = self._match({k: tags[k] for k in keys}, "decision")
            if found:
                exact = keys == FALLBACKS[0]
                break
        q = query.lower()
        found.sort(key=lambda x: (x["tags"]["choice"].replace("_", " ") in q or x["tags"]["choice"] in q,
                                  x["stats"].get("made", {}).get("n", 0) + x["stats"].get("more", {}).get("n", 0)),
                   reverse=True)
        found = _one_per_choice(found, exact)
        patterns = self._match({"game_length": tags["game_length"], "phase": tags["phase"]}, "pattern")
        patterns.sort(key=lambda x: max(v["end"] for v in x["stats"].values()) - min(v["end"] for v in x["stats"].values()),
                      reverse=True)
        return found[:top_k] + patterns[:2]


def impact_source(backend: str | None = None):
    """Where the impact switch reads lessons: Agent Engine ("agentengine") or the file ("file",
    the default). UTOPIA_IMPACT_BACKEND picks it; AGENTIC_MEMORY_BASE_URL and
    UTOPIA_IMPACT_SCOPE locate the Agent Engine store."""
    import os

    backend = backend or os.environ.get("UTOPIA_IMPACT_BACKEND", "file")
    if backend == "agentengine":
        return ImpactStore(os.environ.get("AGENTIC_MEMORY_BASE_URL", "http://localhost:55035"),
                           os.environ.get("UTOPIA_IMPACT_SCOPE", "decision-impact-v1"))
    return FileLessons()
