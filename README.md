# agent-viz

A local map of everything you have going on in Claude Code. Each project is an agency on the map, with its own agents, runs, routines and tools. The sidebar lists the sessions that are waiting for your reply, and an optional chat box lets you work with Claude from the same page.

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

The first load reads your history, which takes around 10 seconds per gigabyte. After that only changed files are read again, so updates are quick. While the page is visible it looks for changes every two minutes and updates itself, unless you are in the middle of something. **Refresh** does it at once.

## What you see

| On the map | In Claude Code |
|---|---|
| Area | A project folder. Subfolders and worktrees are grouped into their project. **Shared agents** holds the ones in `~/.claude/agents`, which any project can use |
| ◆ Agent | Your own sessions, each subagent type, and general helpers |
| ● Run | One session, or one subagent run |
| ◎ Routine | A scheduled task the desktop app runs on this computer |
| ⬡ Tool | A connector, MCP server or browser that an agent used |

There are three views: rings, areas (2D or 3D) and a timeline. Click anything for details.

## Chat

```bash
python3 agent_viz.py --chat
```

This adds a chat panel next to the map. Pick a project, write a message, and Claude Code works in that project's folder. You can also click a session on the map and choose **Continue in chat**.

- It needs the `claude` command, signed in (`claude auth login`). Chats use your own Claude Code settings and count towards your usage.
- Claude asks before it changes anything, and you allow or decline each step in the page. **Allow file edits** and **Plan only** are other choices. **Auto** runs most steps without asking: Claude Code's own automatic check reviews them and blocks risky ones. It can make mistakes, so keep the default for sensitive work. Permission rules in your Claude Code settings still apply, and there is no option to skip permissions altogether.
- Continuing a session works on a copy, so the original stays as it was, including its "waiting" status.
- Open chats end when you stop agent-viz. They are saved as normal Claude Code sessions, so **Refresh** puts them on the map.
- Text only for now: no attachments, and settings are fixed once a chat has started.

Chat is off unless you ask for it, because it lets the page start work on your computer. Requests from other websites are refused, but any program or person that can open pages on this computer's `127.0.0.1` could use it, so don't turn it on on a shared computer.

## Cloud schedules

Schedules that run in your Claude account aren't stored on your computer, and agent-viz never signs in to your account. Claude can list them for you, though. In a Claude Code session, ask:

> List my cloud scheduled tasks with the RemoteTrigger tool, save the raw result to a file, run `python3 agent_viz.py --import-cloud FILE` in the agent-viz folder, then delete the file.

The command then lists the claude.ai project IDs it found. To put schedules under the right project on the map, add those IDs to `cloud` in `config.json`: a project folder joins that project, and any other name becomes an area of its own. You can use one schedule's own ID too.

```json
"cloud": { "chan_…": "~/code/my-shop", "trig_…": "House move" }
```

A paused schedule is left out when an active one has the same times and its name starts the same way.

agent-viz keeps only each schedule's name, times, last result, project ID and connector names, in `cloud.json` next to your settings. The prompts are dropped, but first checked for well-known connectors they name, such as "the Google Drive connector", because Claude doesn't always list those separately. It's a snapshot, so ask again when your schedules change.

## What works where

| | Terminal only | With the Claude desktop app |
|---|---|---|
| Projects, sessions, subagents, tools | Yes | Yes |
| Chat (`--chat`) | Yes | Yes, with the `claude` command installed too |
| Status, "Waiting for you", routines | No | Yes |

It is developed on macOS. The Windows and Linux locations of the desktop app's records are a best guess: please open an issue if yours differ. Chats on claude.ai and other cloud sessions are not included.

## Privacy

- It reads `~/.claude/projects`, the `.claude/agents` folders in your projects and home folder, and the desktop app's session and routine records. It never changes them.
- agent-viz itself makes no network requests, and the page is only served to this computer (`127.0.0.1`).
- The map shows session titles, one-line statuses, pending questions, subagent task names, agent descriptions, tool names, times and pull request links. Unless you use chat, prompts, replies, file contents and folder paths are left out. Titles and statuses can still be sensitive.
- With `--chat`, messages go to Claude through your own Claude Code, and the page shows the recent messages of a session you continue. agent-viz keeps no copy of its own.
- `--export FOLDER` writes a copy that you can host yourself. Read its `data.json` before sharing it.

## Options

| Option | What it does |
|---|---|
| `--chat` | Add the chat box |
| `--days 30` | Look further back (1 to 90, default 14) |
| `--port 9000` | Use another port (default 8790) |
| `--export FOLDER` | Write the page and its data to a folder, then stop |
| `--import-cloud FILE` | Add cloud schedules that Claude listed for you |
| `--no-open` | Don't open the browser |

To rename, recolour or hide projects, or rename a tool, copy `config.example.json` to `config.json` and edit it. The map shows the 12 busiest projects.

## Good to know

Sessions that a schedule started are grouped apart from your own. If one asked you something and the schedule has run again since, it no longer counts as waiting.

General-purpose subagents share one "helpers" group. To split it, give a project `helpers`: `{ "Link checks": "Check " }` groups those whose task starts with "Check ".

Runs of a shared agent are listed under **Shared agents**, not under the project that started them. A line joins the agent to each project that used it. If a project has its own agent with the same name, that one is used and shown there instead.

A project is named after its folder. If you renamed a project but not its folder, set the new name in `config.json`.

Claude Code's records are internal files with no promised format, so an update can break parts of the map. A subagent marked as started may still have failed later: the records don't reliably say.

## Development

```bash
python3 -m unittest discover -s tests
```

`agent_viz.py` reads the records and serves the page, `chat.py` talks to the `claude` command, `web/` is the page (plain JavaScript, no build step), and `demo.py` makes the demo data.

## Licence

MIT. See [LICENSE](LICENSE).
