# Harrison builds

Tools I made to answer a question I kept running into. Each folder works on its own and comes with a small example. All example data is made up.

## Can I trust it?

| Tool | The question it answers |
|---|---|
| [Sealed test](testing/sealed-test) | Does this AI model know when it doesn't know? |
| [Design facts](testing/design-facts) | What is really in this website's design? |

## How does it work, and can I make it?

| Tool | The question it answers |
|---|---|
| [Inside view](making/inside-view) | What does this object look like cut open, and where did each number come from? |
| [Design to print](making/design-to-print) | Will this part print? |

![A drawn stack of sieves with each count labeled](docs/images/inside-view.png)

## What was said, and what do I say next?

| Tool | The question it answers |
|---|---|
| [Call recorder](daily/call-recorder) | What was just said on this call? |
| [Camera prompter](daily/camera-prompter) | How do I read a script and still look at the camera? |

## Check that it all works

```
./run_tests.sh
```

It needs Python 3.10 or newer. Tests that need something extra are skipped, and the output says so.

## Use

Copyright 2026 Harrison Rudd. All rights reserved. No license has been granted yet.
