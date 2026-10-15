"""Build the data for a best-of series recap page from a `utopia-agent bestof` run.

    uv run python tools/series_page.py runs/<...-bestof5-...> tools/templates/series_recap.html OUT.html

Reads bestof.json and every game's result.json, and writes OUT.html: the template with
`__SERIES_DATA__` replaced by the series as JSON (per-game rounds, purchases with their
frames, round timings, and the planner's per-round forecast).
"""

from __future__ import annotations

import html
import json
import re
import sys
import time
from pathlib import Path


def item_of(what: str) -> str | None:
    m = re.match(r"build (\w+) at", what) or re.match(r"launch (\w+)", what)
    if m:
        return m.group(1)
    return "rebels" if what == "buy rebels" else None


AGENTS_MD = Path(__file__).resolve().parents[1] / "AGENTS.md"
MERMAID_INIT = ('%%{init: {"theme": "dark", "themeVariables": {"fontFamily": "Barlow, Helvetica Neue, Arial, sans-serif", '
                '"fontSize": "14px", "primaryColor": "#172440", "primaryBorderColor": "#3a4f78", '
                '"primaryTextColor": "#eef3fb", "lineColor": "#8d9bb6"}}}%%')


#: Every box dark with light text. The viewer's renderer can ignore the init theme
#: (it drew light grey boxes under light text), so style the nodes directly as well;
#: the page's CSS backs this up.
NODE_STYLE = "    classDef default fill:#16233d,stroke:#5b7bb0,stroke-width:1.5px,color:#eef3fb\n"


def agent_flows(names: list[str]) -> str:
    """Each agent's decision-flow diagram and one-line summary, taken from AGENTS.md,
    as hidden panels the scorebug shows on hover. Escaped for HTML: the page's Mermaid
    renderer reads the text back out."""
    text = AGENTS_MD.read_text()
    out = []
    for name in names:
        sec = re.search(rf"^### {re.escape(name)}\n(.*?)(?=^### |^## |\Z)", text, re.S | re.M)
        if not sec:
            continue
        body = sec.group(1)
        summary = re.search(r"^\*\*(.+?)\*\*", body, re.M | re.S)
        diagram = re.search(r"```mermaid\n(.*?)```", body, re.S)
        if not diagram:
            continue
        out.append(
            f'<div class="flow" data-agent="{html.escape(name)}" id="flow-{html.escape(name)}" role="tooltip">'
            f'<div class="flow-head">How the {html.escape(name)} decides</div>'
            f'<p class="flow-sum">{html.escape(" ".join(summary.group(1).split())) if summary else ""}</p>'
            f'<pre class="mermaid">{html.escape(MERMAID_INIT + chr(10) + diagram.group(1) + NODE_STYLE, quote=False)}</pre>'
            f'<p class="flow-src">From AGENTS.md in the project repo</p></div>')
    return "".join(out)


#: Agents renamed since some runs were recorded.
RENAMED = {"planner": "code-planner"}


def canon(name: str | None) -> str | None:
    return RENAMED.get(name, name)


def main() -> None:
    series_dir, template, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    bo = json.loads((series_dir / "bestof.json").read_text())
    bo["a"], bo["b"], bo["champion"] = canon(bo["a"]), canon(bo["b"]), canon(bo["champion"])
    bo["wins"] = {canon(k): v for k, v in bo["wins"].items()}
    for g in bo["games"]:
        g["left"], g["right"], g["winner"] = canon(g["left"]), canon(g["right"]), canon(g["winner"])
        g["series"] = {canon(k): v for k, v in g["series"].items()}
    games = []
    for g in bo["games"]:
        res = json.loads((Path(g["run_dir"]) / "result.json").read_text())
        plays = [{"frame": c["frame"], "side": c["side"], "what": c["what"], "status": c["status"],
                  "reason": c["reason"], "item": item_of(c["what"])}
                 for c in res["command_log"] if item_of(c["what"])]
        planner_side = "L" if g["left"] == "code-planner" else "R" if g["right"] == "code-planner" else None
        forecast = [{"round": n["round"], "forecast_final": n["forecast_final"], "buy": n["buy"]}
                    for n in res.get("agent_notes", {}).get(planner_side, [])] if planner_side else []
        games.append({
            "game": g["game"], "seed": g["seed"], "left": g["left"], "right": g["right"],
            "final": g["final"], "winner": g["winner"], "series": g["series"],
            "per_round": [{"round": r["round"], **{s: {**{k: r[s][k] for k in ("score", "total", "census", "gold")},
                                                       "holdings": r[s].get("holdings", {})}
                                                   for s in ("L", "R")}} for r in res["per_round"]],
            "round_frames": res.get("round_frames", []), "plays": plays, "forecast": forecast,
        })
    data = {"a": bo["a"], "b": bo["b"], "champion": bo["champion"], "wins": bo["wins"],
            "games_scheduled": int(bo["format"].split()[-1]), "rounds": bo["rounds"], "seconds": bo["seconds"],
            "generated": time.strftime("%B %-d, %Y"), "games": games}
    page = (template.read_text()
            .replace("__AGENT_FLOWS__", agent_flows([bo["a"], bo["b"]]))
            .replace("__SERIES_DATA__", json.dumps(data, separators=(",", ":")).replace("</", "<\\/")))
    out.write_text(page)
    print(f"{out}: {len(games)} games, {len(page) // 1024} KB")


if __name__ == "__main__":
    main()
