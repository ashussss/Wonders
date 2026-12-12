"""Webinar title ideas that sell the session: a specific result, a reason to come live, one clear
audience. The AI writes them from the host's topic; the rule-based set below is the fallback and
is also used when the AI answer is unusable. Never invents numbers, names or guarantees."""
import json
import re
from typing import Any, Dict, List

import ai

BANNED = re.compile(r"\b(unlock|elevate|leverage|game.?changer|deep dive|seamless|robust|landscape|ultimate|"
                    r"secret|guarantee[ds]?|revolutioni[sz]e|skyrocket|10x)\b", re.I)
MIN_LEN, MAX_LEN = 25, 80
ANGLES = {
    "outcome": "A specific result for a named audience",
    "contrarian": "Challenges a common belief",
    "mistakes": "What to stop doing",
    "without": "The result without the usual pain",
    "live_only": "A reason to be there live",
    "curiosity": "A question they want answered",
}


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


def fallback(topic: str, audience: str = "", outcome: str = "") -> List[Dict[str, str]]:
    t = (topic or "").strip() or "your topic"
    a = (audience or "").strip()
    o = (outcome or "").strip()
    who = a or "your team"
    res = o or f"get real results from {t}"
    return [
        {"angle": "outcome", "title": f"How {who} can {res}, step by step"},
        {"angle": "contrarian", "title": f"Why most {t} advice fails {who}"},
        {"angle": "mistakes", "title": f"3 {t} mistakes {who} should stop making"},
        {"angle": "without", "title": f"{_cap(res)} without extra work"},
        {"angle": "live_only", "title": f"Live {t} clinic for {who}: bring your questions"},
        {"angle": "curiosity", "title": f"What do the best {who} do differently on {t}?"},
    ]


def _ok(title: Any) -> bool:
    return isinstance(title, str) and MIN_LEN <= len(title.strip()) <= MAX_LEN and not BANNED.search(title)


def _shape(rows: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    return [{"title": r["title"].strip(), "angle": r["angle"], "why": ANGLES.get(r["angle"], ""),
             "length": len(r["title"].strip())} for r in rows]


async def generate(title: str, description: str = "", audience: str = "", count: int = 6) -> List[Dict[str, Any]]:
    topic = (title or description or "").strip()[:200]
    prompt = f"""Write {count} alternative titles for a live webinar.
Current title or topic: {topic}
Description: {(description or '')[:600]}
Audience: {audience or 'not given'}

Each title must make one specific person want to give up an hour, live. Rules:
- 40 to 70 characters, plain words, no clickbait, no hype.
- Promise something the session can really deliver. Never invent statistics, guarantees,
  company names, people or quotes. Use a number only if it fits the topic (3 mistakes, 5 steps).
- Name who it is for, or the situation they are in, when you can.
- Use a different angle in each title, from: outcome (a specific result), contrarian (challenges a belief),
  mistakes (what to stop doing), without (the result without the usual pain), live_only (a reason to be there live),
  curiosity (a question they want answered).
- No em dashes. Never use: unlock, elevate, leverage, game-changer, deep dive, seamless, robust, landscape, ultimate, secret.
Return only JSON: {{"titles":[{{"angle":"outcome","title":"..."}}]}}"""
    try:
        raw = json.loads(ai._clean_json(await ai._call_llm(prompt, max_tokens=2500)))
        rows = [r for r in (raw.get("titles") or []) if isinstance(r, dict) and _ok(r.get("title"))
                and r.get("angle") in ANGLES]
    except Exception:  # noqa: BLE001
        rows = []
    seen, out = set(), []
    for r in rows:
        k = r["title"].strip().lower()
        if k not in seen:
            seen.add(k)
            out.append(r)
    if len(out) < 3:
        out = out + [f for f in fallback(topic, audience) if not BANNED.search(f["title"])][: max(0, count - len(out))]
    return _shape(out[:count])
