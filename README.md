# agent-viz

A local map of everything you have going on in Claude Code. Each project is an agency on the map, with its own agents, runs, routines and tools. The sidebar starts with the sessions that are waiting for your reply.

![The map with made-up demo data](docs/demo.jpg)

Unofficial: not made by or affiliated with Anthropic.

## Try it

You need Python 3.9 or newer. There is nothing to install.

```bash
git clone https://github.com/amngupta/agent-viz.git
cd agent-viz
python3 agent_viz.py --demo
```

That opens the map with made-up data. To see your own:

```bash
python3 agent_viz.py
```

The first load reads your history, which takes around 10 seconds per gigabyte. After that only changed files are read again, so use **Refresh** whenever you want the latest.

## What you see

| On the map | In Claude Code |
|---|---|
| Area | A project folder. Subfolders and worktrees are grouped into their project |
| ◆ Agent | Your own sessions, each subagent type, and general helpers |
| ● Run | One session, or one subagent run |
| ◎ Routine | A scheduled task the desktop app runs on this computer |
| ⬡ Tool | A connector, MCP server or browser that an agent used |

There are three views: rings, areas (2D or 3D) and a timeline. Click anything for details.

## What works where

| | Terminal only | With the Claude desktop app |
|---|---|---|
| Projects, sessions, subagents, tools | Yes | Yes |
| Status, "Waiting for you", routines | No | Yes |

It is developed on macOS. The Windows and Linux locations of the desktop app's records are a best guess: please open an issue if yours differ. Chats on claude.ai and cloud sessions are not included.

## Privacy

- It reads `~/.claude/projects`, the `.claude/agents` folder in your projects, and the desktop app's session and routine records. It never changes them.
- It makes no network requests, and the page is only served to this computer (`127.0.0.1`).
- The map shows session titles, one-line statuses, pending questions, subagent task names, agent descriptions, tool names, times and pull request links. Prompts, replies, file contents and folder paths are left out. Titles and statuses can still be sensitive.
- `--export FOLDER` writes a copy that you can host yourself. Read its `data.json` before sharing it.

## Options

| Option | What it does |
|---|---|
| `--days 30` | Look further back (1 to 90, default 14) |
| `--port 9000` | Use another port (default 8790) |
| `--export FOLDER` | Write the page and its data to a folder, then stop |
| `--no-open` | Don't open the browser |

To rename, recolour or hide projects, or rename a tool, copy `config.example.json` to `config.json` and edit it. The map shows the 12 busiest projects.

## Good to know

Claude Code's records are internal files with no promised format, so an update can break parts of the map. A subagent marked as started may still have failed later: the records don't reliably say.

## Development

```bash
python3 -m unittest discover -s tests
```

`agent_viz.py` reads the records and serves the page, `web/` is the page (plain JavaScript, no build step), and `demo.py` makes the demo data.

## Licence

MIT. See [LICENSE](LICENSE).
