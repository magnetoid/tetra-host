"""Attacks on apps, found by CrowdSec. How it runs is in watching.py."""

from app.plugins import Plugin, PluginMeta

plugin = Plugin(
    PluginMeta(
        "crowdsec", "Attacks", "Who attacks your apps, found by CrowdSec in the server's log", requires=("security",),
        pauses="Nobody watches for attacks. Those that were found are kept.",
    ),
)
