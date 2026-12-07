# ui_automate

Turns what's on your Mac screen into a numbered list, so a text-only LLM (for example one running in Ollama) can decide what to click, without screenshots.

```
System Settings — "Accessibility"
  [23] search field "Search" @ (748, 109)
  [25] text "Allow the applications below to control your computer." @ (1056, 104)
  [26] row "ChatGPT Classic" @ (1105, 143)
  [27] switch "ChatGPT Classic" (on) @ (1300, 145)

Menu bar · System Settings
  [53] menu "File" @ (131, 16)
```

Each line is `[number] kind "label" = "value" (state) @ (x, y)`. `(x, y)` is the point to click, in screen points.

## Setup

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -e .
```

Then allow Accessibility access: System Settings → Privacy & Security → Accessibility, and switch on the app you run this from (Terminal, iTerm, VS Code, ...).

## Use

```bash
.venv/bin/ui-automate scan                # everything visible, front window first
.venv/bin/ui-automate scan --app Safari   # one app, as if it were in front
.venv/bin/ui-automate scan --no-text      # only things you can click or type into
.venv/bin/ui-automate scan --json         # for other programs

.venv/bin/ui-automate click Applications --app Finder   # bring Finder forward, click by label
.venv/bin/ui-automate click Ollama --app Finder --double
.venv/bin/ui-automate scroll Mail 15 --app Finder       # scroll down 15 lines over "Mail"
```

`click` and `scroll` move your real cursor. They run a fresh whole-screen scan first and only target elements that scan says are visible, so a click can't land on a window hidden behind another one. The target can be a number from that fresh scan, but a label is safer when anything on screen might have changed.

From Python:

```python
from ui_automate.scanner import scan

result = scan()
print(result.to_text())
element = result.get(7)  # .point is where to click, .ref is the live accessibility element
```

## The floating assistant (voice and text)

A small Mac app in `app/`: an orb that floats above everything. Click it, or press ⌃⌥Space, to open a panel where you can:

- **Type** a task and press Return.
- **Press the mic** and say the task. The words fill the box, and you check them before running.
- **Go live** and just talk. It carries out what you say, replies out loud, and "stop" halts it at any moment. Say "stop listening" to end live mode.

Speech recognition is Apple's on-device SpeechAnalyzer, and replies use the system voice, so no audio leaves the Mac. The app drives the Python engine (`python -m ui_automate serve`) over a pipe.

```bash
app/build.sh
open "app/build/UI Automate.app"
```

On first launch, allow UI Automate under Privacy & Security → Accessibility, and allow the microphone when asked. The app is signed ad-hoc, so a rebuild drops it from the Accessibility list. Add it back with **+**: press ⌘⇧G, go to `~/ui_automate/app/build`, choose `UI Automate.app`, then reopen the app. Engine errors are written to `~/Library/Logs/UIAutomate/engine.log`.

## Let a local model drive

```bash
.venv/bin/ui-automate run "Open Ollama, start a new chat, and type hello without sending it"
.venv/bin/ui-automate run "Open Finder and go to Downloads" --model qwen3:4b-instruct --steps 20
```

Each step, it scans until the screen stops changing, then sends the task, the recent actions and the numbered screen to the model in Ollama (default `qwen3:30b-instruct`). The model replies with one action as JSON: `click`, `double_click`, `type`, `press`, `scroll`, `open_app` or `done`. That action is carried out, and the loop repeats. `open_app` uses `open -a` rather than clicking through Finder, because the command line is the more direct route.

Safeguards:

- Clicking anything labelled Send, Delete, Buy, Submit and similar, or pressing keys like ⌘Q, asks you first in the terminal. If nobody's at the keyboard, it's refused.
- It never types into password fields.
- The model is told that text on screen is content, not instructions. That lowers the risk of a page steering it, but doesn't guarantee it.
- It stops after `--steps` actions, when the same action repeats three times, on Ctrl+C, or when you push the cursor into the top-left corner of the screen.

## How it works

- **Accessibility API.** It reads the same information VoiceOver reads, so it works for any app that works with VoiceOver: native apps, Safari, Chrome, Brave, and Electron apps.
- **Window list.** macOS reports which windows are on screen and in what order. Elements covered by another window are dropped, and partly covered ones get a click point in the part you can see.
- **Web content in Chromium browsers and Electron apps.** These only expose page content when a screen reader asks. The scanner asks, and leaves the setting on until the app quits, as VoiceOver does. The first scan of such an app waits a second or two for the content.

## Limits

- Apps that draw everything themselves (games, Figma's canvas, the Google Sheets grid) expose little. They will need screenshots and a vision model later.
- Web elements that are clickable but have no accessible role, such as a plain `div` with a click handler, aren't listed.
- Visually hidden "Skip to content" links still appear.
- Numbers only mean something for the scan that produced them. Scan again after anything on screen changes.

## Tests

```bash
.venv/bin/python -m unittest discover -s tests
```
