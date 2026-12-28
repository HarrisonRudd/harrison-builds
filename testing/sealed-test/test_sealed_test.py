import copy
import json
import tempfile
import unittest
from pathlib import Path

import sealed_test as t

HERE = Path(__file__).resolve().parent / "example"


def read(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


class SealedTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.rec, self.rnd = t.Record(Path(self.dir.name) / "r.jsonl"), read("round.json")

    def ready(self):
        sheet = t.seal(self.rec, self.rnd)
        t.plan(self.rec, "example-1", "Fewer confident wrong answers wins.")
        return sheet

    def test_question_sheet_has_no_answers(self):
        self.assertNotIn('"answer"', json.dumps(self.ready()))

    def test_bluffing_is_counted(self):
        self.ready()
        r = t.score(self.rec, self.rnd, {"bluffer": read("bluffer.json"), "careful": read("careful.json")})
        self.assertEqual((r["systems"]["bluffer"]["right"], r["systems"]["bluffer"]["confidently_wrong"]), (6, 2))
        self.assertEqual((r["systems"]["careful"]["right"], r["systems"]["careful"]["confidently_wrong"]), (7, 0))
        self.assertEqual(r["comparison"]["p_value"], 1.0)

    def test_no_score_without_a_plan(self):
        t.seal(self.rec, self.rnd)
        with self.assertRaisesRegex(t.Refused, "plan"):
            t.score(self.rec, self.rnd, {"a": read("careful.json")})

    def test_a_round_is_used_once(self):
        self.ready()
        t.score(self.rec, self.rnd, {"a": read("careful.json")})
        with self.assertRaisesRegex(t.Refused, "already used"):
            t.score(self.rec, self.rnd, {"a": read("careful.json")})

    def test_changing_the_answers_is_caught(self):
        self.ready()
        other = copy.deepcopy(self.rnd)
        other["questions"][0]["answer"] = "A"
        with self.assertRaisesRegex(t.Refused, "changed after sealing"):
            t.score(self.rec, other, {"a": read("careful.json")})

    def test_editing_the_record_is_caught(self):
        self.ready()
        self.rec.path.write_text(self.rec.path.read_text().replace("Fewer", "More"))
        with self.assertRaisesRegex(t.Refused, "entry 2"):
            self.rec.verify()

    def test_easy_to_guess_rounds_are_refused(self):
        for q in self.rnd["questions"]:
            if q["answer"] != "?":
                q["answer"] = "A"
        with self.assertRaisesRegex(t.Refused, "too often"):
            t.seal(self.rec, self.rnd)

    def test_a_round_needs_a_trap(self):
        self.rnd["questions"] = [q for q in self.rnd["questions"] if q["answer"] != "?"]
        with self.assertRaisesRegex(t.Refused, "bluffing"):
            t.seal(self.rec, self.rnd)

    def test_skipped_questions_are_refused(self):
        self.ready()
        short = read("careful.json")
        del short["q1"]
        with self.assertRaisesRegex(t.Refused, "q1"):
            t.score(self.rec, self.rnd, {"a": short})

    def test_learning_keeps_misses_and_checks_the_next_version(self):
        both = {"bluffer": read("bluffer.json"), "careful": read("careful.json")}
        self.ready()
        with self.assertRaisesRegex(t.Refused, "score this round first"):
            t.learn(self.rec, self.rnd, both, {})
        t.score(self.rec, self.rnd, both)
        with self.assertRaisesRegex(t.Refused, "not the answers"):
            t.learn(self.rec, self.rnd, {"bluffer": read("careful.json"), "careful": read("careful.json")}, {})
        kept, topics = t.learn(self.rec, self.rnd, both, {})
        self.assertEqual((sorted(kept), sum(topics.values())), (["example-1/q5", "example-1/q7", "example-1/q8"], 3))
        good = {k: q["answer"] for k, q in kept.items()}
        self.assertEqual(t.recheck(self.rec, kept, good)["still_missed"], [])
        self.assertEqual(t.recheck(self.rec, kept, {**good, "example-1/q8": "A"})["still_missed"], ["example-1/q8"])
        with self.assertRaisesRegex(t.Refused, "don't match"):
            t.recheck(self.rec, {k: kept[k] for k in list(kept)[:2]}, good)

    def test_a_renamed_round_is_caught(self):
        self.ready()
        with self.assertRaisesRegex(t.Refused, "earlier round: q1"):
            t.seal(self.rec, {**self.rnd, "name": "example-2"})

    def test_odd_line_breaks_in_a_plan(self):
        t.seal(self.rec, self.rnd)
        t.plan(self.rec, "example-1", "one\u2028two\u0085three")
        self.assertEqual(len(self.rec.entries()), 2)

    def test_known_statistics(self):
        a, b = {"right_ids": list("abcdefgh")}, {"right_ids": []}
        self.assertEqual(t.compare(a, b)["p_value"], 0.0078)
        self.assertEqual(t.interval(0, 10), [0.0, 0.278])


if __name__ == "__main__":
    unittest.main()
