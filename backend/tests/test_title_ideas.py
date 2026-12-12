import asyncio
import _growth_helpers  # noqa: F401
import ai
import title_ideas as ti


def run(c):
    return asyncio.run(c)


def test_fallback_when_ai_down(monkeypatch):
    async def dead(*a, **k):
        return "{}"
    monkeypatch.setattr(ai, "_call_llm", dead)
    out = run(ti.generate("Supply staff budgets", audience="school business managers"))
    assert len(out) == 6 and all(ti.MIN_LEN <= o["length"] <= 100 for o in out)
    assert {o["angle"] for o in out} <= set(ti.ANGLES)


def test_filters_bad_ai_titles(monkeypatch):
    async def fake(*a, **k):
        return ('{"titles":[{"angle":"outcome","title":"Unlock the ultimate secret to budgets"},'
                '{"angle":"outcome","title":"How school leaders cut supply spend this term"},'
                '{"angle":"nope","title":"A title with a made up angle for tests"},{"angle":"mistakes","title":"x"}]}')
    monkeypatch.setattr(ai, "_call_llm", fake)
    out = run(ti.generate("Budgets"))
    assert out[0]["title"] == "How school leaders cut supply spend this term"
    assert not any("Unlock" in o["title"] for o in out) and len(out) >= 3
