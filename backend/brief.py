"""
Sentinel briefing + Verifier.

The Sentinel turns the ranked anomalies into a short briefing: what it found,
which early signals deserve attention, what to watch. The model only sees a
compact evidence pack (profile highlights, top anomalies, template meanings),
and every statement must cite evidence ids from that pack:
  A-0003 (an anomaly), T41 (a template), M2 (a mined metric).

The Verifier is deterministic and checks each statement:
  - it cites at least one id, and every cited id exists in the evidence pack;
  - every number it quotes appears in the evidence pack.
Statements that fail are sent back once with the reasons; any that still fail
are dropped and counted. Nothing reaches the screen without a citation.
"""
from __future__ import annotations

import json
import re

import pandas as pd

from . import llm
from .config import DATASETS, processed_dir

TOP_ANOMALIES = 6
BRIEF_TIMEOUT_S = 600  # a laptop CPU writes ~3-5 tokens/s

SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "findings": {
            "type": "array",
            "items": {"type": "object", "properties": {
                "text": {"type": "string"}, "cites": {"type": "array", "items": {"type": "string"}}},
                "required": ["text", "cites"]},
        },
        "early_signals": {
            "type": "array",
            "items": {"type": "object", "properties": {
                "text": {"type": "string"}, "cites": {"type": "array", "items": {"type": "string"}}},
                "required": ["text", "cites"]},
        },
        "watch": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["headline", "findings", "early_signals", "watch"],
}

SYSTEM = (
    "You are the Sentinel, a log analysis agent writing a briefing for an on-call engineer. "
    "You get an evidence pack: a system profile and the top anomalies found by statistical detectors. "
    "Write: a one-sentence headline; 3 findings (the most important anomalies and what they mean "
    "operationally); 1 or 2 early signals (anomalies that come BEFORE larger ones, listed in "
    "'precedes', which may warn of trouble ahead); and up to 3 components or message types to watch. "
    "Rules: every finding and early signal must cite the ids it relies on (A-xxxx for anomalies, "
    "I-xxx for incidents, T<n> for message templates, M<n> for metrics) in its cites list. Only use numbers that appear in "
    "the evidence pack, copied exactly. Do not speculate beyond the evidence. Plain language, at most "
    "25 words per item."
)


def _fmt(x) -> str:
    if x is None:
        return "n/a"
    if isinstance(x, float):
        return f"{x:g}"
    return str(x)


def evidence_pack(ds: str) -> tuple[dict, set[str]]:
    out = processed_dir(ds)
    prof = json.loads((out / "profile.json").read_text(encoding="utf-8"))
    anomalies = json.loads((out / "anomalies.json").read_text(encoding="utf-8"))
    ann = json.loads((out / "annotations.json").read_text(encoding="utf-8")) \
        if (out / "annotations.json").exists() else {}
    metrics = {m["id"]: m for m in json.loads((out / "metrics.json").read_text(encoding="utf-8"))}

    def tdesc(tid: int) -> dict:
        a = ann.get(str(tid), {})
        return {"id": f"T{tid}", "meaning": a.get("meaning"), "severity": a.get("severity"),
                "failure_signal": a.get("failure_signal")}

    # only what survived the Skeptic reaches the briefing
    anomalies = [a for a in anomalies if a.get("skeptic", {}).get("verdict", "upheld") == "upheld"]
    top = anomalies[:TOP_ANOMALIES]
    # include anything the top anomalies point to as an early signal
    ids = {a["id"] for a in top}
    for a in list(top):
        for p in a.get("precedes", [])[:2]:
            if p["id"] not in ids:
                extra = next((x for x in anomalies if x["id"] == p["id"]), None)
                if extra:
                    top.append(extra)
                    ids.add(extra["id"])
    early = [a for a in anomalies if a.get("precedes")][:4]
    for a in early:
        if a["id"] not in ids:
            top.append(a)
            ids.add(a["id"])

    items = []
    valid: set[str] = set()
    for a in top:
        valid.add(a["id"])
        temps = [tdesc(t["id"]) for t in a.get("templates", [])[:3]]
        temps = temps[:2]
        for t in temps:
            valid.add(t["id"])
        item = {
            "id": a["id"], "detector": a["detector"], "what": a["title"],
            "start": a["start"][:16], "end": a["end"][:16], "severity": a["severity"],
            "value": a.get("value"), "baseline": a.get("baseline"), "ratio": a.get("ratio"),
            "corroborated_by": a.get("corroborated_by", []),
            "templates": temps,
            "precedes": [{"id": p["id"], "lead": p["lead"]} for p in a.get("precedes", [])[:3]],
        }
        if a.get("metric", "").startswith("M") and a["metric"] in metrics:
            item["metric"] = {"id": a["metric"], "name": metrics[a["metric"]]["name"]}
            valid.add(a["metric"])
        if a.get("session_count"):
            item["sessions_affected"] = a["session_count"]
        if a.get("incident"):
            item["incident"] = a["incident"]
            valid.add(a["incident"])
        items.append(item)

    pack = {
        "system": f"{prof['title']}: {prof['description']}",
        "span": f"{prof['start'][:16]} to {prof['end'][:16]} ({prof['hours']} hours)",
        "lines": prof["lines"],
        "templates": prof["templates"],
        "error_rate": prof["error_rate"],
        "top_components": [{"name": c["component"], "lines": c["n"], "errors": c["err"]}
                           for c in prof["components"][:6]],
        "anomalies": items,
    }
    return pack, valid


_NUM = re.compile(r"(?<![A-Za-z\-])\d[\d,]*(?:\.\d+)?")


def _numbers_in(text: str) -> set[str]:
    return {n.replace(",", "").rstrip(".") for n in _NUM.findall(text)}


def verify(draft: dict, pack: dict, valid: set[str]) -> dict:
    blob = render_pack(pack)
    known_nums = {n.replace(",", "").rstrip(".") for n in _NUM.findall(blob)}
    # parts of dates and times ("2017-05-17T06:25" makes 17, 05, 06, 25 quotable)
    known_nums |= set(re.findall(r"\d+", blob)) | {x.lstrip("0") for x in re.findall(r"\d+", blob)}
    # ids are cited separately, their digits are not quoted numbers
    id_digits = {re.sub(r"\D", "", v).lstrip("0") for v in valid} | {re.sub(r"\D", "", v) for v in valid}
    report = {"checked": 0, "passed": 0, "problems": []}
    for section in ("findings", "early_signals"):
        for i, item in enumerate(draft.get(section, [])):
            report["checked"] += 1
            cites = [c.strip() for c in item.get("cites", []) if isinstance(c, str)]
            bad = [c for c in cites if c not in valid]
            text = item.get("text", "")
            nums = {n for n in _numbers_in(re.sub(r"\b(?:A-\d{4}|I-\d{3}|[TM]\d+)\b", "", text))
                    if n not in id_digits}
            unknown = sorted(n for n in nums if n not in known_nums and n.lstrip("0") not in known_nums)
            ok_cites = [c for c in cites if c in valid]
            problems = []
            if not ok_cites:
                problems.append("cites no evidence id from the pack")
            if bad:
                problems.append(f"cites ids not in the pack: {', '.join(bad)}")
            if unknown:
                problems.append(f"quotes numbers not in the pack: {', '.join(unknown)}")
            item["cites"] = ok_cites
            item["verified"] = not problems
            item["problems"] = problems
            if problems:
                report["problems"].append({"section": section, "index": i, "text": text[:120],
                                           "problems": problems})
            else:
                report["passed"] += 1
    return report


CUT_OFF_FEEDBACK = ("Your previous answer was invalid or cut off before it finished. Answer again, "
                    "shorter: every item under 20 words, compact JSON.")


def feedback_prompt(report: dict) -> str:
    if not report.get("problems"):
        return CUT_OFF_FEEDBACK
    lines = ["Your previous briefing failed verification:"]
    for p in report["problems"]:
        lines.append(f"- {p['section']}[{p['index']}] \"{p['text']}\": {'; '.join(p['problems'])}")
    lines.append("Rewrite the whole briefing. Fix every problem: cite only ids in the pack and copy "
                 "numbers exactly from the pack (or leave numbers out).")
    return "\n".join(lines)


def render_pack(pack: dict) -> str:
    """The evidence pack as compact text: about half the tokens of JSON."""
    out = [pack["system"], f"Span: {pack['span']}. Lines: {pack['lines']}. Templates: {pack['templates']}. "
           f"Error rate: {pack['error_rate']}.",
           "Top components: " + "; ".join(f"{c['name']} ({c['lines']} lines, {c['errors']} errors)"
                                          for c in pack["top_components"]), "", "Anomalies:"]
    for a in pack["anomalies"]:
        line = f"{a['id']} [{a['severity']}] {a['what']} ({a['detector']}), {a['start']} to {a['end']}"
        if a.get("value") is not None:
            line += f", value {_fmt(a['value'])}"
            if a.get("baseline") is not None:
                line += f" vs baseline {_fmt(a['baseline'])}"
            if a.get("ratio") is not None:
                line += f" ({_fmt(a['ratio'])}x)"
        if a.get("sessions_affected"):
            line += f", {a['sessions_affected']} sessions affected"
        if a.get("metric"):
            line += f", metric {a['metric']['id']} '{a['metric']['name']}'"
        if a["corroborated_by"]:
            line += f", also seen by {', '.join(a['corroborated_by'])}"
        if a.get("incident"):
            line += f", part of incident {a['incident']}"
        out.append(line)
        for t in a["templates"][:2]:
            sig = t.get("failure_signal")
            out.append(f"   {t['id']}: {t['meaning'] or 'no annotation'}"
                       f"{f' (failure signal: {sig})' if sig not in (None, 'none') else ''}")
        for pr in a["precedes"]:
            out.append(f"   precedes {pr['id']} by {pr['lead']}")
    return "\n".join(out)


async def draft_brief(ds: str, pack: dict, feedback: str | None = None,
                      on_progress: llm.ProgressFn | None = None) -> llm.LLMResult:
    user = "Evidence pack:\n" + render_pack(pack)
    if feedback:
        user += "\n\n" + feedback
    return await llm.chat_json(SYSTEM, user, SCHEMA, max_tokens=700, timeout=BRIEF_TIMEOUT_S,
                                on_progress=on_progress)


def finalize(ds: str, draft: dict, report: dict, rounds: int, meta: dict) -> dict:
    """Drop statements that never passed, persist, return the briefing."""
    final = {
        "headline": draft.get("headline", "").strip(),
        "findings": [f for f in draft.get("findings", []) if f.get("verified")],
        "early_signals": [f for f in draft.get("early_signals", []) if f.get("verified")],
        "watch": [w for w in draft.get("watch", []) if isinstance(w, str)][:4],
        "verification": {**report, "rounds": rounds,
                         "dropped": report["checked"] - report["passed"]},
        **meta,
    }
    (processed_dir(ds) / "brief.json").write_text(json.dumps(final, indent=1), encoding="utf-8")
    return final
