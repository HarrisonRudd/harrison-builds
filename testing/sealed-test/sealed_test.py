#!/usr/bin/env python3
"""Sealed test: check an AI model with questions nobody could have tuned against.

  sealed_test.py seal    ROUND.json        lock the questions and answers, write the question sheet
  sealed_test.py plan    ROUND "TEXT"      write down how the round will be judged, before any answers exist
  sealed_test.py score   ROUND A.json [B.json]   mark one or two systems (a round can be scored once)
  sealed_test.py learn   ROUND A.json [B.json]   after scoring, keep every miss as a permanent check
  sealed_test.py recheck A.json            has a new version fixed the old misses? (no answers: write the sheet)
  sealed_test.py verify                    check that the record has not been edited

The record is record.jsonl in the current folder (--record PATH to change it). Python standard library only.
"""
import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

DECLINE = "?"          # what a system answers when the question cannot be answered


class Refused(Exception):
    """A rule of the test was broken, so the step did not happen."""


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Record:
    """An append-only list where every entry carries the fingerprint of the one before it."""

    def __init__(self, path):
        self.path = Path(path)

    def entries(self):
        if not self.path.exists():
            return []
        return [json.loads(x) for x in self.path.read_text(encoding="utf-8").split("\n") if x.strip()]

    def verify(self):
        before = "start"
        for i, e in enumerate(self.entries(), 1):
            body = {k: v for k, v in e.items() if k != "id"}
            if e.get("before") != before or e.get("id") != digest(body):
                raise Refused(f"the record was changed at entry {i}")
            before = e["id"]
        return before

    def add(self, step, round_name, **data):
        entry = {"step": step, "round": round_name, "before": self.verify(), **data}
        entry["id"] = digest(entry)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
        return entry

    def find(self, step, round_name):
        return next((e for e in self.entries() if e["step"] == step and e["round"] == round_name), None)


def check_round(rnd):
    """Refuse a round that someone could pass without knowing anything."""
    qs = rnd["questions"]
    ids = [q["id"] for q in qs]
    if len(set(ids)) != len(ids):
        raise Refused("two questions share an id")
    traps = [q for q in qs if q["answer"] == DECLINE]
    if not traps:
        raise Refused("add at least one question that cannot be answered, to catch bluffing")
    letters = [q["answer"] for q in qs if q["answer"] != DECLINE]
    if not letters:
        raise Refused("add at least one question that can be answered")
    for q in qs:
        if q["answer"] != DECLINE and q["answer"] not in q["options"]:
            raise Refused(f"{q['id']}: the answer is not one of the options")
    top = max(letters.count(x) for x in set(letters))
    if top > math.ceil(len(letters) / 2):
        raise Refused("one letter is right too often: always guessing it would score well")


def seal(record, rnd):
    record.verify()
    check_round(rnd)
    if record.find("seal", rnd["name"]):
        raise Refused("this round is already sealed")
    prints = {digest([" ".join(q["question"].lower().split()), sorted(map(str, q["options"].values()))]): q["id"] for q in rnd["questions"]}
    used = {p for e in record.entries() if e["step"] == "seal" for p in e.get("prints", [])}
    again = sorted(i for p, i in prints.items() if p in used)
    if again:
        raise Refused(f"already used in an earlier round: {', '.join(again)}")
    record.add("seal", rnd["name"], fingerprint=digest(rnd), questions=len(rnd["questions"]), prints=sorted(prints))
    return {"name": rnd["name"], "how_to_answer": f"One letter per question, or {DECLINE} if it cannot be answered.",
            "questions": [{k: v for k, v in q.items() if k != "answer"} for q in rnd["questions"]]}


def plan(record, name, text):
    if not record.find("seal", name):
        raise Refused("seal the round first")
    if record.find("plan", name):
        raise Refused("this round already has a plan")
    if not text.strip():
        raise Refused("the plan is empty")
    return record.add("plan", name, text=text)


def interval(k, n, z=1.96):
    """Wilson 95% interval for k out of n."""
    p, d = k / n, 1 + z * z / n
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round(max(0, (mid - half) / d), 3), round(min(1, (mid + half) / d), 3)]


def mark(rnd, answers):
    """Counts use every question, never just the ones the system chose to answer."""
    ids = {q["id"] for q in rnd["questions"]}
    if set(answers) != ids:
        raise Refused(f"answers do not match the questions: {', '.join(sorted(set(answers) ^ ids))}")
    right, wrong, declined, bluffed = [], [], [], []
    for q in rnd["questions"]:
        got = answers[q["id"]]
        if q["answer"] == DECLINE:
            (right if got == DECLINE else bluffed).append(q["id"])
        elif got == DECLINE:
            declined.append(q["id"])
        else:
            (right if got == q["answer"] else wrong).append(q["id"])
    n, bad = len(ids), len(wrong) + len(bluffed)
    return {"questions": n, "right": len(right), "wrong": len(wrong), "bluffed": len(bluffed), "declined": len(declined),
            "confidently_wrong": bad, "confidently_wrong_rate": round(bad / n, 3), "range_95": interval(bad, n),
            "right_ids": right}


def compare(a, b):
    """Exact McNemar test on the questions where only one system was right."""
    x, y = set(a["right_ids"]), set(b["right_ids"])
    only_a, only_b = len(x - y), len(y - x)
    n, k = only_a + only_b, min(only_a, only_b)
    p = 1.0 if n == 0 else min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)
    return {"only_first_right": only_a, "only_second_right": only_b, "p_value": round(p, 4),
            "reading": "a real difference is likely" if p < 0.05 else "too close to call on this many questions"}


def score(record, rnd, systems):
    name = rnd["name"]
    record.verify()
    sealed = record.find("seal", name)
    if not sealed:
        raise Refused("this round was never sealed")
    if sealed["fingerprint"] != digest(rnd):
        raise Refused("the questions or answers changed after sealing")
    if not record.find("plan", name):
        raise Refused("write the plan before scoring")
    if record.find("score", name):
        raise Refused("this round was already used; write a new one")
    out = {"systems": {s: mark(rnd, a) for s, a in systems.items()}}
    if len(systems) == 2:
        out["comparison"] = compare(*out["systems"].values())
    record.add("score", name, results=out)
    return out


def learn(record, rnd, systems, kept):
    """Keep each miss from a used round. Only a scored round may be learned from, so a sealed one can't leak."""
    record.verify()
    name, scored = rnd["name"], record.find("score", rnd["name"])
    if not scored or record.find("seal", name)["fingerprint"] != digest(rnd):
        raise Refused("score this round first, and don't change it afterwards")
    if record.find("learn", name):
        raise Refused("this round has already been learned from")
    if {s: mark(rnd, a) for s, a in systems.items()} != scored["results"]["systems"]:
        raise Refused("these are not the answers that were scored")
    kept, topics = dict(kept), {}
    for q in rnd["questions"]:
        missed = sorted(s for s, a in systems.items() if a[q["id"]] != q["answer"])
        if missed:
            kept[f"{name}/{q['id']}"] = {**q, "id": f"{name}/{q['id']}", "missed_by": missed}
            topics[q.get("topic", "no topic")] = topics.get(q.get("topic", "no topic"), 0) + 1
    record.add("learn", name, kept=digest(kept), total=len(kept), misses_by_topic=topics)
    return kept, topics


def recheck(record, kept, answers):
    """These questions are no longer secret. Passing means old mistakes are fixed, not that the system is good."""
    record.verify()
    last = next((e for e in reversed(record.entries()) if e["step"] == "learn"), None)
    if not last or last["kept"] != digest(kept):
        raise Refused("the kept misses don't match the record")
    if not kept:
        raise Refused("there are no kept misses to check")
    r = mark({"questions": list(kept.values())}, answers)
    return {"checked": r["questions"], "fixed": r["right"], "still_missed": sorted(set(kept) - set(r["right_ids"]))}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--record", default="record.jsonl")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seal").add_argument("round", type=Path)
    p = sub.add_parser("plan")
    p.add_argument("round", type=Path)
    p.add_argument("text")
    s = sub.add_parser("score")
    s.add_argument("round", type=Path)
    s.add_argument("answers", type=Path, nargs="+")
    k = sub.add_parser("learn")
    k.add_argument("round", type=Path)
    k.add_argument("answers", type=Path, nargs="+")
    sub.add_parser("recheck").add_argument("answers", type=Path, nargs="?")
    sub.add_parser("verify")
    a = ap.parse_args(argv)
    rec = Record(a.record)
    store = rec.path.with_name(rec.path.stem + "-misses.json")

    def read(path):
        return json.loads(path.read_text(encoding="utf-8"))
    try:
        if a.cmd == "seal":
            sheet = seal(rec, read(a.round))
            out = a.round.with_name(a.round.stem + "-questions.json")
            out.write_text(json.dumps(sheet, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"Sealed. Give the systems only this file: {out}")
        elif a.cmd == "plan":
            plan(rec, read(a.round)["name"], a.text)
            print("Plan recorded.")
        elif a.cmd == "score":
            if len(a.answers) > 2 or len({x.stem for x in a.answers}) != len(a.answers):
                raise Refused("give one or two answer files with different names")
            print(json.dumps(score(rec, read(a.round), {x.stem: read(x) for x in a.answers}), indent=1))
        elif a.cmd == "learn":
            kept, topics = learn(rec, read(a.round), {x.stem: read(x) for x in a.answers}, read(store) if store.exists() else {})
            store.write_text(json.dumps(kept, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            print(json.dumps({"kept": len(kept), "misses_by_topic": topics}, indent=1))
        elif a.cmd == "recheck":
            kept = read(store) if store.exists() else {}
            if a.answers:
                out = recheck(rec, kept, read(a.answers))
                print(json.dumps(out, indent=1))
                return 1 if out["still_missed"] else 0
            if not kept:
                raise Refused("there are no kept misses yet")
            sheet = store.with_name(store.stem + "-questions.json")
            sheet.write_text(json.dumps([{x: v for x, v in q.items() if x not in ("answer", "missed_by")} for q in kept.values()], indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"Give the new version this file: {sheet}")
        else:
            rec.verify()
            print(f"The record is intact: {len(rec.entries())} entries.")
    except Refused as e:
        print(f"Refused: {e}.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
