# Keys of the picker

The picker opens in vim normal mode. `?` shows these keys (`ctrl-t` is there only with `command-bridge`):

```
vim normal mode (the picker opens in it)
  i or /       search (type to filter; 12 jumps to line 12)
  esc          back to normal mode
  j / k        down / up
  ctrl-d / u   half page down / up
  ctrl-b / f   page up / down
  ctrl-y / e   scroll a line
  H / M / L    top / middle / bottom of the page
  gg / G       first / last
  zz           centre (sessions page)
  tab / s-tab  next / previous machine
  enter        attach or focus (machine line: new session)
  n            new tmux session on the cursor row's machine
  N            new agent: machine, resume or new, tmux session
  p or P       switch sessions / agents page (also ctrl-l / ctrl-h)
  q            quit
  ?            these keys (move the cursor to close)

agents page
  d / z / u    mark done / idle, unmark
  x x          end the agent (x asks, x again within 3 s ends it)
  alt-a        only agents that need you
  alt-m        main agents (own tmux pane) <-> all agents, subagents included
  alt-l        only agents that changed since you last looked
  alt-g        by project group <-> flat; a ── group ── line is a header, enter folds it
  alt-o        fold / unfold every group (enter folds the one under the cursor)
  alt-v        move the cursor row (or the selection, or a whole group) to a project group
  space        select the row (then B); ctrl-space works in search mode too
  B            answer the selection (or the cursor row's state section) at once: a
               preview, then text or 1/2/3; permission prompts need ! and y
  ctrl-t       ask the assistant; on an agent row it gets that agent as context

anywhere
  ctrl-s       send text to the agent
  ctrl-p       toggle the preview
  ctrl-r       read all machines again
  alt-n        new agent on the cursor row's machine
```
