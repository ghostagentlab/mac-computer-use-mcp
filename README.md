# mac-computer-use-mcp

<!-- mcp-name: io.github.ghostagentlab/mac-computer-use-mcp -->

An MCP server that lets AI apps (Claude Desktop, Claude Code, Cursor, and others)
see and control your Mac: take screenshots, click, type, scroll and drag.

> Early version (0.1). Mac only, main display only.

[![ghostagentlab/mac-computer-use-mcp MCP server](https://glama.ai/mcp/servers/ghostagentlab/mac-computer-use-mcp/badges/score.svg)](https://glama.ai/mcp/servers/ghostagentlab/mac-computer-use-mcp)

![An AI dragging a slider puzzle on a Mac, with the red "AI is controlling this Mac" badge showing](https://raw.githubusercontent.com/ghostagentlab/mac-computer-use-mcp/main/media/gif/3.5.gif)

![How it works: your AI app talks to mac-computer-use-mcp over MCP, which sees your Mac's screen and moves its mouse and keyboard](https://raw.githubusercontent.com/ghostagentlab/mac-computer-use-mcp/main/docs/how-it-works.svg)

## Why this one

- **Clicks land where the model aims, on any screen.** Retina screens use two
  coordinate systems, and AI apps quietly shrink big screenshots. Both make
  clicks miss. This server picks the screenshot size itself, tells the model
  that size, and converts every coordinate back to the real screen.
- **Pin-point aim when it matters.** `zoom` shows part of the screen at full
  Retina sharpness, and the AI can then click straight on the zoomed image for
  tiny targets like window buttons.
- **Natural mouse movement.** The pointer glides along a gentle curve instead
  of teleporting, so you can follow what the AI is doing. Hover menus and drag
  targets also get the in-between positions they expect. Like a hand, clicks
  land a few points from dead centre, and typing has a natural rhythm.
- **You can always see it, and stop it.** While the AI works, a red
  "AI is controlling this Mac" badge with a **Stop** button sits in a top corner
  (it moves aside if the AI needs what's underneath).
- **Windows on another monitor still work.** The AI only sees the main display.
  When the front window is on another monitor, the AI is told, and only if its
  task needs that window does it bring it over (`bring_window`). It goes back as
  soon as the AI says it's done.
- **One AI at a time.** If two AI apps use the server, the second waits its turn
  instead of fighting over the mouse.

## Tools

| Tool | What it does |
|---|---|
| `screenshot` | Screenshot of the main display, with the pointer marked |
| `zoom` | Close-up of part of the screen at full Retina sharpness |
| `click` | Left, right or middle click; single, double or triple |
| `hold` | Press and hold a mouse button in place (0.5 to 30 seconds) |
| `move_mouse` | Move the pointer without clicking |
| `drag` | Press, move and release with any button: sliders, moving windows, selecting text |
| `scroll` | Scroll up, down, left or right over a point |
| `type_text` | Type any text, including accents, symbols and emoji |
| `press_key` | Keys and shortcuts, like `return`, `cmd+space`, `cmd+shift+4` |
| `bring_window` | Bring the front window over from another monitor, when the task needs it |
| `done` | The AI calls it when finished: puts moved windows back and frees the screen |
| `resume` | Allow actions again after you pressed Stop (the AI calls it when you say "carry on") |
| `screen_info` | Screen size, screenshot size, pointer position, permission status |

`click`, `hold` and `move_mouse` take `in_zoom=true` to aim using the last zoomed
image instead of the screenshot.

Typing sends finished characters rather than simulated Shift presses, so a
dropped key-up can never leave Shift stuck and turn the rest into CAPITALS.

## Install

Requires macOS. The quick way uses [uv](https://docs.astral.sh/uv/)
(`brew install uv`), which downloads and runs the server for you.

### Claude Code: as a plugin

Type this inside Claude Code:

```
/plugin install mac-computer-use --marketplace ghostagentlab/mac-computer-use-mcp
```

On older versions of Claude Code, use two steps instead:

```
/plugin marketplace add ghostagentlab/mac-computer-use-mcp
/plugin install mac-computer-use@ghostagentlab
```

### Claude Code: one line in Terminal

```sh
claude mcp add mac-computer-use -- uvx mac-computer-use-mcp
```

### Claude Desktop, Cursor and others

Add this to the app's MCP config:

```json
{
  "mcpServers": {
    "mac-computer-use": {
      "command": "uvx",
      "args": ["mac-computer-use-mcp"]
    }
  }
}
```

If the app says it can't find `uvx`, put its full path instead (run `which uvx`
in Terminal to see it, e.g. `/opt/homebrew/bin/uvx`).

### Without uv

Requires Python 3.10+.

```sh
pip install mac-computer-use-mcp
```

Or from source:

```sh
git clone https://github.com/ghostagentlab/mac-computer-use-mcp.git
cd mac-computer-use-mcp
python3 -m venv .venv
.venv/bin/pip install -e .
claude mcp add mac-computer-use -- "$PWD/.venv/bin/mac-computer-use-mcp"
```

For other apps, use the full path to `.venv/bin/mac-computer-use-mcp` as the `command`.

### macOS permissions

The app that runs the server (Terminal, Claude, Cursor...) needs two permissions,
in **System Settings > Privacy & Security**:

- **Screen & System Audio Recording**: for screenshots
- **Accessibility**: for mouse and keyboard control

Restart the app after granting them. The `screen_info` tool shows whether both are on.

## Settings

| Environment variable | Values | Default |
|---|---|---|
| `MAC_CU_MOTION` | `instant`, `natural`, `slow` (slow is easy to watch) | `natural` |
| `MAC_CU_SCATTER` | How far clicks land from dead centre, in points. `0` = exact | `5` |
| `MAC_CU_INDICATOR` | `1` shows the badge, `0` hides it | `1` |
| `MAC_CU_AIM_ASSIST` | Pull clicks that land in a window's shadow back inside it | `0` |
| `MAC_CU_TURN_IDLE` | If the AI never calls `done`, its turn ends after this many idle seconds | `30` |
| `MAC_CU_QUEUE_WAIT` | Seconds a second AI app waits for the screen | `60` |
| `MAC_CU_SAVE_SCREENSHOTS` | Also save screenshots in the run log | `0` |
| `MAC_CU_HOME` | Folder for run logs | `~/.mac-computer-use` |

Each turn writes a log of every action to `~/.mac-computer-use/runs/<time>/actions.jsonl`.
Typed text is not logged, only its length, since it may be a password.

Checking and moving windows uses System Events, so macOS asks once whether the app running
the server may control it. If you say no, windows simply stay where they are.

## Safety

This gives an AI control of your real mouse and keyboard. Watch it while it
runs, and keep your hands off the mouse and keyboard while it works.

**To stop it,** press **Stop** on the red badge, or move the mouse into any
screen corner. The current movement or typing halts at once, and the AI is told
to stop and ask you what to do. Every action is refused until you tell the AI
to continue; it then calls `resume` and carries on.

A watchdog also cancels any single action that runs far too long and lets go of
held mouse buttons and keys.

Resuming relies on the AI being honest that you said "carry on". If an AI
resumes by itself, press Stop again and stop using that model.

## On Glama

This server is listed on [Glama](https://glama.ai/mcp/servers/ghostagentlab/mac-computer-use-mcp).
There you can browse its tools and check its quality score.

## Development

```sh
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

## License

MIT
