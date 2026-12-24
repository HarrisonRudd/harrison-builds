# Design facts

**What is really in this website's design?**

Design reviews often start with opinion. This starts with a count: how many text sizes, colors and corner shapes the code uses, whether someone can get around by keyboard, and which lines deserve a second look.

## Try it

```
python3 collect.py --name prompter --root ../../daily/camera-prompter --out ~/design-facts
```

It writes one file, `facts.json`, and prints a short summary. It never changes the code it reads, and it skips files that look like they hold passwords or keys.

## Limits

- It reads code. It doesn't open the page, so it can't judge how the page looks.
- Each flagged line is a place to look, not a mistake.
