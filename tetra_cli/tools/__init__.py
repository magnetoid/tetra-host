"""The tools that AI apps get, a file for each area.

A tool is a name, a description for the AI, what it takes, whether it changes something (``write``) and a call of the
API. The same list serves ``tetra mcp serve`` and the panel's own ``/mcp``.
"""

from typing import Any

from tetra_cli.tools import apps, domains, monitoring, projects

TOOLS: list[dict[str, Any]] = [*projects.TOOLS, *apps.TOOLS, *domains.TOOLS, *monitoring.TOOLS]
