# Camera prompter

**How do I read a script and still look at the camera?**

It shows your script in a small window you can place right under the camera. It scrolls at a steady speed or at the pace of your voice. It's one web page and works offline.

![A script in large type under a row of controls](../../docs/images/camera-prompter.png)

## Try it

Open `prompter.html` in Chrome and drop a script on it. Or load one ahead of time:

```
python3 build.py example-script.md --open
```

Lines that start with `SAY`, `ASK`, `LISTEN FOR` and `NOTE` are shown differently, so you know which ones to read aloud. Leave a blank line between them.

## Limits

- The window that stays on top needs Chrome or Edge.
- Following your exact words needs speech recognition that runs on your device. Without it, the page goes by how loud your voice is.
- Loading a PDF with `build.py` needs the `pypdf` package.
