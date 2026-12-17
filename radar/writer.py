"""Optional AI editor: rewrites each story as a plain headline, one line on what happened and one on why it
matters, and opens the edition with three sentences on the day. Works from the headlines and the outlets'
own teasers only, and is told never to add facts that are not in them.

Runs only when the ANTHROPIC_API_KEY secret is set; without it the edition goes out with the outlets' headlines.
Text already written earlier the same day is kept, so each story is written once.
"""
import json
import os
import re
import sys

import requests

MODEL = os.environ.get("NEWS_MODEL") or "claude-sonnet-5-5"
URL = "https://api.anthropic.com/v1/messages"

EDITOR = """You are the morning editor of Grain Radar, a short daily news brief on food, farming, commodities,
shipping and the politics that moves them. Readers are curious people who want to stay on top of the world, and
traders. Write plain, confident English: short words, no hype, no moralising, no charity or campaign tone.
Use only facts present in the input. Never add numbers, names, causes or forecasts that are not there.
If the input does not say enough for a line, return an empty string for it. Answer with JSON only."""


def ask(prompt, max_tokens=4000):
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        return None
    r = requests.post(URL, timeout=180, headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                                                 "content-type": "application/json"},
                      json={"model": MODEL, "max_tokens": max_tokens, "system": EDITOR,
                            "messages": [{"role": "user", "content": prompt}]})
    r.raise_for_status()
    text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0)) if m else None


def _pick(ed, n=36):
    """The stories worth writing: what the edition shows, plus the best foreign-language ones to translate."""
    want = set(ed["top"]) | {i for ids in ed["desks"].values() for i in ids}
    foreign = [r["id"] for r in ed["ranked"] if r["lang"] != "en" and not r.get("lang_ok")][:6]
    want |= set(foreign)
    return [r for r in ed["ranked"] if r["id"] in want and not r.get("what")][:n]


def write_edition(ed, prev=None):
    todo = _pick(ed)
    # top stories written earlier without cards get another pass for them
    todo += [r for r in ed["ranked"] if r["id"] in set(ed["top"]) and r.get("what") and not r.get("cards") and r not in todo][:3]
    need_lead = not (prev and prev.get("lead")) or len(todo) >= 8
    if not todo and not need_lead:
        ed["lead"] = (prev or {}).get("lead", [])
        return ed
    stories = [{"id": r["id"], "headline": r["headline"], "outlets": r["sources"][:5], "teaser": r.get("teaser", "")[:280],
                "desk": r["desk"], "language": r["lang"]} for r in todo]
    shown = [{"headline": r.get("ai_headline") or r["headline"], "outlets": r["n_sources"]}
             for r in ed["ranked"] if r["id"] in set(ed["top"])]
    card_ids = [r["id"] for r in todo if r["id"] in set(ed["top"])][:5]
    prompt = (
        "Today's stories (headline, outlets that carry it, the outlet's teaser, desk, language):\n"
        + json.dumps(stories, ensure_ascii=False)
        + "\n\nToday's top stories, most important first:\n" + json.dumps(shown, ensure_ascii=False)
        + """

Write:
1. For each story id: "headline" (a clear English headline, at most 12 words; translate if the story is not in English),
   "what" (one sentence, at most 28 words: what happened), "why" (one sentence, at most 22 words: what it means for
   food, prices, farmers, shipping or trade; "" if the input does not support it).
2. "lead": three short sentences on the day across the top stories, most important first, at most 22 words each.
3. For these ids only: """ + json.dumps(card_ids) + """, also "cards": four cards that tell the story to someone
   tapping through on a phone, each {"k": label, "t": a short line of at most 9 words, "d": one sentence of at most 24 words}.
   Labels in order: "What happened", "Why it matters", "Who feels it", "What to watch". Use only facts in the input;
   if the input cannot support all four, return "cards": [].
Return {"lead": [..3 strings..], "stories": {"<id>": {"headline": "", "what": "", "why": "", "cards": []}}}""")
    try:
        out = ask(prompt)
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"writer: skipped ({type(e).__name__}: {str(e)[:120]})", file=sys.stderr)
        out = None
    if not out:
        ed["lead"] = (prev or {}).get("lead", [])
        return ed
    byid = {r["id"]: r for r in ed["ranked"]}
    for sid, w in (out.get("stories") or {}).items():
        r = byid.get(sid)
        if not r or not isinstance(w, dict):
            continue
        if w.get("headline"):
            r["ai_headline"] = w["headline"].strip()
        r["what"] = (w.get("what") or "").strip()
        r["why"] = (w.get("why") or "").strip()
        cards = [c for c in (w.get("cards") or []) if isinstance(c, dict) and c.get("t")]
        if len(cards) == 4:
            r["cards"] = [{"k": str(c.get("k", ""))[:30], "t": str(c["t"])[:90], "d": str(c.get("d", ""))[:200]} for c in cards]
        if r["lang"] != "en" and r.get("ai_headline"):
            r["lang_ok"] = True
    lead = [s.strip() for s in (out.get("lead") or []) if isinstance(s, str) and s.strip()]
    ed["lead"] = lead[:3] or (prev or {}).get("lead", [])
    ed["written_by"] = MODEL
    print(f"writer: wrote {len(out.get('stories') or {})} stories with {MODEL}")
    return ed


def write_week(wk, path):
    """Two or three sentences on the week, written once a day."""
    try:
        old = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    if old.get("lead") and old.get("to") == wk["to"]:
        wk["lead"] = old["lead"]
        return wk
    items = [{"headline": r.get("ai_headline") or r["headline"], "what": r.get("what") or "", "days_in_news": len(r["days"])}
             for r in wk["top"]]
    if not items:
        return wk
    try:
        out = ask("This week's biggest stories:\n" + json.dumps(items, ensure_ascii=False)
                  + '\n\nWrite "lead": three short sentences on what defined the week, most important first, '
                    'at most 24 words each. Return {"lead": [..]}', max_tokens=800)
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"writer: week skipped ({type(e).__name__})", file=sys.stderr)
        out = None
    if out and out.get("lead"):
        wk["lead"] = [s for s in out["lead"] if isinstance(s, str)][:3]
    return wk
