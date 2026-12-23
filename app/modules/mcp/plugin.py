from fastapi import FastAPI

from app.modules.mcp.address import router as address
from app.modules.mcp.api import router as api
from app.plugins import Contributes, Item, PluginMeta


class McpPlugin:
    # The tools themselves are in tetra_cli/mcp.py, one list for this address and `tetra mcp serve`.
    meta = PluginMeta(
        "mcp", "AI apps", "Connect Claude and other AI apps that look at projects and act for you",
        pauses="Every connected AI app stops at once. The keys work again when you switch it on.",
        contributes=Contributes(account_sections=(Item("mcp.ai-apps", "AI apps", 20),)),
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(api)
        app.include_router(address)
