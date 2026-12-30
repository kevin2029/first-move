# hinge-opener

Drafts a one-sentence Hinge opener in your own style for the profile open in BlueStacks Air.
It scrolls the profile with adb, screenshots it (up to 8, stops at the bottom), and asks a **local** vision model (`qwen3-vl:4b-instruct` via Ollama) for one opener based on your examples. Nothing leaves your Mac, and there's no API key or cost.

It **never taps Send or messages anyone**. The opener is copied to your clipboard, and **Put in Hinge** can type it into the comment box you opened; you review, edit and send it yourself.

## Setup

1. **adb**: if `adb version` fails, download Google's platform-tools and unzip to `~/Library/Android/platform-tools` (the script also finds it there without PATH):
   https://dl.google.com/android/repository/platform-tools-latest-darwin.zip
2. In BlueStacks Air: Settings → Advanced → enable **Android Debug Bridge (ADB)**.
3. **Ollama and the model** (about 3.3 GB):
   ```bash
   brew install ollama
   ollama serve &        # or let the script start it
   ollama pull qwen3-vl:4b-instruct
   ```
4. **Python packages** (Python 3.10+):
   ```bash
   python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
   ```
5. Run `cp style_examples.example.txt style_examples.txt`, then add 5–15 of your own openers to `style_examples.txt`, one per line, and delete the placeholder. This file and `settings.json` are in `.gitignore`, so they stay on your Mac.

## Use

```bash
source .venv/bin/activate && python hinge_opener.py
```

This opens the **control window**:

- **Auto mode** (checkbox at the top, off by default): one press of Capture now or the hotkey captures the profile, writes the line and puts it in Hinge (random ♥, comment box, typing). You only check it and tap **Send Like**. Regenerate in auto mode replaces the line in the comment box.
- **Start hotkey / Capture now**: turn the Ctrl+Option+H hotkey on or off, or capture the open profile with a click.
- **Opener**: the result, editable, copied to your clipboard automatically. **Regenerate** writes a new line from the same screenshots without scrolling again. Thumbnails show what the model saw.
- **Settings**: model, language (Auto / English / Dutch), creativity, max screenshots, scroll pause, extra instructions, letter-by-letter typing and typo rate (e.g. "playful, no questions"). Saved to `settings.json` and applied immediately.
- **My openers**: edit and save `style_examples.txt` right in the window.
- **Put in Hinge**: taps a random ♥ visible on screen (photo or prompt), taps the comment box and types the opener, then stops. **It never taps Send Like**; you check it and send it yourself. If you've already opened a comment box, it uses that one instead. If no heart is visible, scroll a little and try again. Emoji and accented letters can't be typed this way, so for those press ⌘V in BlueStacks instead.
  - **Type letter by letter** (on by default): types one character at a time with uneven pauses, and now and then hits a neighbouring key, pauses, deletes it and fixes it. The **Typos** slider sets how often (default 4% of letters), and **Typing time** sets roughly how long one line takes, from 0.2 s to 20 s (default 1 s). Below about 4 s it types in quick bursts of 2–3 letters, like fast thumb typing, since each keystroke command takes ~21 ms; slower settings type one letter at a time. Every backspace gets a short pause around it so Hinge doesn't drop it, so lines with typos take a bit longer at the fastest settings (set Typos to 0% for a true 0.2 s). Turn it off to type instantly.
- **History**: your last 10 openers; click one to copy it.

The script starts Ollama itself if it isn't running. Start each profile scrolled to the top.

Terminal-only modes: `python hinge_opener.py --cli` (hotkey, no window) and `python hinge_opener.py --once` (capture once and exit).

**Hotkey permission:** the first time, macOS will ask to allow your terminal app under System Settings → Privacy & Security → **Accessibility** (and possibly **Input Monitoring**). Allow it and restart the terminal.

## Options (environment variables)

| Variable | Default |
|---|---|
| `HINGE_MODEL` | `qwen3-vl:4b-instruct`, the starting model (switch any time in the window; `ollama pull` others first) |
| `HINGE_HOTKEY` | `<ctrl>+<alt>+h` (pynput format) |
| `HINGE_ADB_DEVICE` | `127.0.0.1:5555` |
| `OLLAMA_HOST` | `http://localhost:11434` |

## Notes

- **How lines are made:** first the model lists the 3 most specific details of her profile (her prompt answers first, then unusual photo details). Then it builds the line with a fixed recipe: pick one detail, give it a twist (pun, "are you X, because Y", cheeky assumption, playful bet), make it about the two of you, optionally end with an easy question, under 20 words. The prompt includes example lines in English and Dutch, written for this tool. The details step runs once per capture, so Regenerate stays fast.
- **Language:** in Auto, the model is first asked whether her prompt answers are Dutch or English, then writes the line in that language. Force it with the Language setting if it guesses wrong. Accents are dropped when typing (café → cafe) because Android's typing is plain text only. The 2B model's Dutch is weak, which is why 4B is the default.
- **Put in Hinge replaces** what's already in the comment box (select all, delete, type), so you can Regenerate and put again.
- Openers never end with a full stop: trailing `.` or `...` is removed (`?` and `!` stay).
- The default is the 4B model: about 2–7 s per line, with much better Dutch and wordplay. `qwen3-vl:2b-instruct` is faster (under 1 s) but its lines, and especially its Dutch, are weaker; switch under Model. Use the `-instruct` tags: the plain tags are "thinking" models that are slow and can return nothing.
- The script scrolls the profile and, only when you press Put in Hinge, taps one ♥ and types into its comment box. It never taps Send Like, skips (✕), or sends. Hinge hides its buttons from Android's accessibility tree, so hearts are found visually; only the right side of the screen is searched, so the ✕ and rewind buttons can't be hit.
- Hinge's terms prohibit automated tools. Typing one line you've reviewed is low-key, but use it at your own risk.
- Screenshots are kept in memory only and never saved to disk.
- If it stops scrolling too early, raise **Scroll pause** in the window; for finer control, adjust the threshold in `looks_same()`.

## Contributing

Fork the repo, push to a branch on your fork and open a pull request. Collaborators can push branches to this repo directly.

## License

[MIT](LICENSE)
