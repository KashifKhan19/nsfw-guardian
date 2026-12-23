# NSFW Guardian

Desktop tool for parents. It checks the screen about once a second, and if it finds nudity it covers the screen with a black window. It can also email a parent.

Everything runs on the computer. Screenshots are checked by [NudeNet](https://github.com/notAI-tech/NudeNet), a small model that works offline, and deleted straight after. The email only says that something was found. No image is sent.

## How it works

1. A background thread takes a screenshot with `mss`.
2. NudeNet returns labels with scores. Faces and covered areas are ignored, and only exposed areas above 0.5 count.
3. The main thread shows or hides a full-screen black window made with Tkinter.
4. If email is set up, one message goes out, then none for five minutes.

Tkinter has to stay on the main thread, so the two threads talk through a `threading.Event`.

## Running it

```bash
pip install -r requirements.txt
python nsfw_guardian.py
```

Press Esc to hide the black window, and Ctrl+C in the terminal to stop.

Settings are environment variables, all optional:

| Variable | Meaning |
|---|---|
| `MONITOR_INDEX` | Which screen to watch. Default is 1. |
| `EMAIL_SENDER`, `EMAIL_PASSWORD` | Gmail address and an app password |
| `EMAIL_RECEIVER` | Who gets the alert |

## Limits

- It watches one screen at a time.
- The model makes mistakes both ways, so it does not replace talking to your child.
- It is easy to close, and it does not hide itself. Use it only on your own family's computers, and tell the people who use them.
