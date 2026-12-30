# Openers, drawings and names

## Openers

An opener shows a session. They are tried in the order of `openers` until one works; `--here` attaches in the terminal
you are in.

- `hyprland` focuses a window that already shows the session.
- `kitty` opens a new window with the class `orberad-tmux-launcher`.
- `command` runs your `open_command`.

To have those windows float in Hyprland, add a rule of your own (check the syntax of your Hyprland version):

```
windowrule = float, class:^(orberad-tmux-launcher)$
```

Another terminal needs only a setting. One word must be exactly `{attach}`, and `{title}` may appear in the others:

```toml
[plugins.tmux-launcher]
open_command = ["foot", "--title", "{title}", "{attach}"]
```

With `open_command` set and no `openers` given, the order is `["hyprland", "command"]`.

To make `orberad attach REF` of Orberad use these openers:

```toml
[attach]
opener = "tmux-launcher"
```

`orberad attach --here` does not reach an opener. Use `orberad tmux-launcher attach --here REF`.

## Your own drawings

The preview of a machine shows a small drawing with its name. For your own, write the art file, one table per machine:

```toml
[box1]
colour = 33
text = """
 [::]
 box1
"""
```

At most 30 lines of 80 columns. Colour escape codes are kept, every other control sequence is removed.
`orberad tmux-launcher art box1` shows the result and the path of the file.

## Renaming

`orberad rn` renames only windows and sessions whose name is a number or the name of a shell or tool. It reads your own
tmux servers, never the one Orberad runs its agents on. It prints the plan and asks before it changes anything
(`-n` only prints, `-y` applies). Without a terminal and without `-y` it only prints.

The names come from the directories of the panes. With a model set up, the model proposes names too:

- Before the first send it shows how much goes where and asks. `-y` does not answer this question. Another address or
  model asks again. Without a terminal and an earlier yes, nothing is sent.
- What is sent: the last 8 lines of each pane (at most 140 characters each, 24000 in all), the program and the
  directory, and the names of sessions and windows. Secrets are removed from all of it as far as they are recognised,
  which is not a guarantee.
- `--no-model` sends nothing. `http://` is refused for other machines unless `allow_http = true`.

The model is set in `config.toml`. It is off without `url`.

```toml
[plugins.tmux-launcher.model]
url = "http://127.0.0.1:11434"
api = "ollama"
model = "YOUR-MODEL"
```

| key | default | meaning |
|---|---|---|
| `url` | none | base address of the model server; no user name or password in it |
| `model` | required | the model's name |
| `api` | `"openai"` | `openai` (OpenAI-compatible) or `ollama` |
| `key_file` | `""` | file with a bearer token, readable by you only |
| `allow_http` | `false` | allow `http://` to another computer |
| `timeout_s` | 60 | seconds for one request, 1 to 600 |
| `max_output` | 65536 | bytes read from the answer, 1024 to 1048576 |
| `max_tokens` | 400 | tokens asked of the model, 16 to 4096 |
