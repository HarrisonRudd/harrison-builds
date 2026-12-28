# Call recorder

**What was just said on this call?**

It records what your Mac plays, adds your microphone if you ask, and writes the words out as people speak. The recording and the text stay on your computer.

**Tell people before you record them.** In some places everyone has to agree.

## Try it

```
./build.sh
~/CallRecorder/bin/call-recorder start weekly-call --mic
~/CallRecorder/bin/call-recorder check     # what's new since you last looked
~/CallRecorder/bin/call-recorder stop
```

To write out a recording you already have, use `call-recorder transcribe FILE`.

## Limits

- Mac only, with macOS 26 or newer. It needs Apple's command line tools to build.
- macOS asks for permission to record the screen and sound the first time.
- It stops by itself after 20 quiet minutes. Change that with `--auto-stop MINUTES`, or `--auto-stop 0` to never stop.
- It doesn't say who is speaking.
- Names and numbers can come out wrong. Check them against the audio.
