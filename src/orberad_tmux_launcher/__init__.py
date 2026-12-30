"""Pick any tmux session or agent in the terminal, and open it or go to its window."""

# Nothing of core is imported here: the callbacks of the picker import this package.

__version__ = "0.1.0"

_COMMANDS = {
    "tmux-agents": ("the picker, on the agents page", "Agents", "allow"),
    "rn": ("give numbered tmux sessions and windows a name", "Rename", "refuse"),
    "tmux-renamer": ("the same as rn", "Rename", "refuse"),
}


class Plugin:
    id = owner = "tmux-launcher"
    requires: tuple[str, ...] = ()
    optional = ("command-bridge",)

    def register(self, api) -> None:
        from orberad.kernel import config
        from orberad.kernel.contrib import (
            AttachOpener,
            CliCommand,
            DoctorCheck,
            SettingsSchema,
        )

        from orberad_tmux_launcher import doctor, openers, places, settings

        kept = settings.Registered(api.paths, api.settings, api.store)
        settings.remember(kept)
        api.on_ready(lambda booted: setattr(kept, "booted", booted))
        section = config.load(api.paths).section(settings.SECTION)  # config files only
        api.points.define(
            "tmux-launcher.openers",
            openers.Opener,
            key="id",
            doc="ways to show an attached terminal",
        )
        api.points.contribute(
            "core.settings", SettingsSchema("tmux-launcher", "server", settings.SCHEMA)
        )
        api.points.contribute(
            "core.cli",
            CliCommand(
                "tmux-launcher",
                "pick a tmux session or an agent and open it",
                "orberad_tmux_launcher.cli:Launcher",
                inside_agent="allow",
            ),
        )
        for word in settings.words(section):
            text, target, inside = _COMMANDS[word]
            item = CliCommand(
                word, text, f"orberad_tmux_launcher.cli:{target}", inside_agent=inside
            )
            api.points.contribute("core.cli", item)
        api.points.contribute("core.attach_openers", AttachOpener("tmux-launcher", places.reopen))
        api.points.contribute(
            "core.doctor_checks", DoctorCheck("tmux-launcher.tools", doctor.check)
        )
        for item in openers.BUILTIN:
            api.points.contribute("tmux-launcher.openers", item)


def contributor() -> Plugin:
    return Plugin()
