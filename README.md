# actl-tmux-launcher

One picker in the terminal for every tmux session on your machines and every agent that runs in them.
Pick one and it opens. A plugin of [agentctl-core](https://github.com/Vasissualiyp/agentctl-core).

![The agents page of the picker: the agent that waits for a permission comes first, its prompt is previewed below the list](docs/screenshots/agents.png)

## What it does

- A tree of machines, sessions and windows, or one row per agent with the ones that need you first.
- A preview of the conversation or the screen beside or below the list.
- Enter opens it in this terminal, in a new window, or focuses the window that already shows it.
- Send text, answer several agents at once, mark them done, end them, start a new session or agent.
- `actl rn` gives numbered tmux sessions and windows real names.

![The sessions page: a tree of machines, sessions and windows](docs/screenshots/sessions.png)

Both pictures show made-up machines with stand-in agents (`fake`) instead of real coding agents.

## What you need

- agentctl-core, interface 1.13 or newer (below 2).
- tmux, and fzf 0.54 or newer for the picker. `list`, `attach` and `rename` work without fzf.
- Optional: kitty (a new window), Hyprland (focus a window that is open).
- Optional plugin: [actl-command-bridge](https://github.com/Vasissualiyp/actl-command-bridge), to ask an
  assistant from the picker.

## Install

1. Install [agentctl-core](https://github.com/Vasissualiyp/agentctl-core) and check it with `actl doctor`.
2. Add the plugin. It shows what it declares and asks before it installs:

   ```
   actl plugin add https://github.com/Vasissualiyp/actl-tmux-launcher
   ```

3. No setting is needed. `actl doctor` says which programs are missing.
4. See that it works: `actl tmux-launcher` opens the picker, `q` leaves it. If the web server runs,
   `actl web restart` adds the settings to its page.

**From a checkout** instead of step 2:

```toml
[plugins]
paths = ["~/src/actl-tmux-launcher"]
```

**Update, switch off, remove:**

```
actl plugin update tmux-launcher
actl plugin disable tmux-launcher     # back on: actl plugin enable tmux-launcher
actl plugin remove tmux-launcher      # --purge also deletes its state and settings
```

## Use it

1. Run `actl tmux-launcher`. The picker opens on the sessions page, in vim normal mode.
2. Press `p` for the agents page, `j` and `k` to move, `/` to search.
3. Press Enter to open the row. `?` shows all keys; they are listed in [docs/keys.md](docs/keys.md).

| command | what it does |
|---|---|
| `actl tmux-launcher` | the picker; `--agents` starts on the agents page, `--here` attaches in this terminal, `--window` opens the picker in a window of its own, `--query TEXT` |
| `actl tmux-agents` | the same as `actl tmux-launcher --agents` |
| `actl tmux-launcher list [--agents] [--json]` | the page once, as text |
| `actl tmux-launcher attach REF` or `HOST SESSION [WINDOW]` | open one agent or window; `--here` in this terminal |
| `actl rn [HOST]`, `actl tmux-renamer`, `actl tmux-launcher rename` | give numbered sessions and windows names |
| `actl tmux-launcher art [HOST]` | the drawing of a machine |

For the short words alone, add to your shell:

```
alias rn='actl rn'
alias tmux-agents='actl tmux-agents'
alias tmux-renamer='actl tmux-renamer'
```

## Settings

In `~/.config/agentctl-core/config.toml`, under `[plugins.tmux-launcher]`. The first four can also be
changed on the web's settings page. The others are read from the config files only, because they name
programs, files or addresses.

| Setting | Default | Meaning |
|---|---|---|
| `start_page` | `"sessions"` | page the picker opens: `sessions` or `agents` |
| `refresh_s` | `20` | seconds between readings while the picker is open, 5 to 3600 |
| `preview` | `"auto"` | place of the preview: `auto`, `right`, `down`, `off` |
| `preview_turns` | `6` | turns of a conversation in the preview, 1 to 40 |
| `commands` | `["tmux-agents", "rn", "tmux-renamer"]` | which extra command words exist |
| `openers` | `["hyprland", "kitty"]` | tried in this order; with `open_command` set: `["hyprland", "command"]` |
| `open_command` | `[]` | your own terminal; one word must be exactly `{attach}` |
| `art_file` | `""` | your drawings; empty: `tmux-launcher-art.toml` beside `config.toml` |
| `model` | none | a model server that proposes names for `rn`; off without `url` |

Openers for other terminals, your own drawings, and renaming with a model (with the keys of `model`):
[docs/openers.md](docs/openers.md).

## Privacy and security

- The picker sends nothing outside your machines. Two things you choose can: a model for `rn` (below), and `ctrl-t`,
  which hands your question, and the agent on the cursor row, to the assistant of `command-bridge`. Other machines are
  reached through agentctl's transports, and `ssh -t` to attach.
- Names, titles, screens and model answers are treated as hostile text: control sequences are removed, names reach tmux
  and programs as separate words, and no name is part of a shell command in a key binding.
- While the picker is open, fzf listens on a loopback port, protected by a key that is new for each run. Other users
  cannot read the key; a program that runs as you can, as it can type into your terminals.
- Inside an agent the picker gets no rights of a person: agentctl refuses `kill`, `answer` and the like as it would on
  the command line, and `rn` is refused. The same holds when an agent calls the picker's own scripts. An agent that
  detaches itself from its harness and clears `ACTL_AGENT` looks like a person to every `actl` command.
- Files: a private run directory while the picker is open (removed also when the picker is killed);
  `<cache>/plugins/tmux-launcher` (last reading, windows that were opened, why a window was or was not focused);
  `<state>/plugins/tmux-launcher` (your view choices, models you said yes to). The last reading holds session names,
  titles and attention lines.

## Limits and what is not verified

- Tested with stand-ins for every window manager, terminal, remote machine and model server. Opening
  windows with a real kitty or Hyprland is not verified.
- On another machine, agentctl's own tmux server is known only once an agent runs on it. To name it yourself, set
  `tmux_socket` of that host in agentctl's inventory.
- A machine that does not answer keeps the rows last read from it, with the reason.
- A terminal window for a machine needs a transport that can open one (SSH can).

## For other plugins

The point `tmux-launcher.openers` adds another way to open a session:
[docs/for-plugins.md](docs/for-plugins.md).

## Development

The tests need agentctl-core with its dev tools, tmux, and fzf for the picker tests (they are skipped without it).

```
uv pip install -e '../agentctl-core[dev]'
python -m pytest            # all tests
scripts/check fast          # format, lint, tests without e2e
scripts/check e2e           # the whole picker on two stand-in machines
ACTL_SHOTS=/some/directory scripts/check e2e   # and save the screens
```

The tests use private tmux servers, temporary homes and stand-ins for every window manager, terminal and server.

## Licence

AGPL-3.0-or-later. See [LICENSE](LICENSE).
