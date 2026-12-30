# For other plugins

The point `tmux-launcher.openers` takes an `orberad_tmux_launcher.openers.Opener`:

```python
from orberad_tmux_launcher.openers import Opener


def show(job):
    ...  # job.title is clean text, job.attach a full command that shows the session
    return True  # False: the next opener is tried


class Plugin:
    id = owner = "my-desk"
    optional = ("tmux-launcher",)

    def register(self, api):
        missing = lambda: ""  # or why it cannot be used now
        api.points.contribute("tmux-launcher.openers", Opener("desk", "my desk", missing, show))
```

Its manifest lists `tmux-launcher` under `[optional]`, and the person puts `"desk"` into `openers`.
