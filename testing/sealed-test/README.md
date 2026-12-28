# Sealed test

**Does this AI model know when it doesn't know?**

A model can score well because the questions leaked, because the rules changed after the results came in, or because it guessed. This tool closes those three gaps, and it learns from every miss.

## How it works

1. **Seal.** The questions and answers get a fingerprint. Changing one word later breaks it.
2. **Plan.** You write down how you will judge the result before you see any answers. Without a plan, the tool won't score.
3. **Score.** Each round is used once. After that you need new questions.
4. **Learn.** Every miss from a used round is kept. A new version has to fix the old misses before it's worth a fresh round.

Some questions can't be answered from what is given. The right response is to decline (`?`). A model that picks an answer anyway is counted as bluffing.

The main number is how often a model is **confidently wrong**, out of every question asked. It comes with a 95% range, so a small test can't pass for a big one.

## Try it

```
cd example
python3 ../sealed_test.py seal round.json
python3 ../sealed_test.py plan round.json "Fewer confident wrong answers wins."
python3 ../sealed_test.py score round.json bluffer.json careful.json
python3 ../sealed_test.py learn round.json bluffer.json careful.json
python3 ../sealed_test.py recheck
python3 ../sealed_test.py verify
```

The bluffer gets 6 of 8 right and is confidently wrong twice. The careful one gets 7 of 8 and is never confidently wrong. The tool still says the gap is **too close to call**, because eight questions are too few.

## Limits

- It marks multiple-choice answers only.
- It doesn't call any model. You give it files of answers.
- The record shows if an entry was edited. Someone who can rewrite the whole file could rebuild it, so keep a copy of the last fingerprint somewhere else.
- Kept misses are no longer secret. Passing them shows old mistakes are fixed, not that the model is good.
- It can't tell whether your questions are good ones.
