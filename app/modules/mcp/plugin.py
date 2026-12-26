from fastapi import FastAPI

from app.modules.mcp.address import router as address
from app.modules.mcp.api import router as api
from app.modules.mcp.oauth import router as sign_in
from app.plugins import Choice, Contributes, Item, PluginMeta, Setting


class McpPlugin:
    # The tools themselves are in tetra_cli/mcp.py, one list for this address and `tetra mcp serve`.
    meta = PluginMeta(
        "mcp", "AI apps", "Connect Claude and other AI apps that look at projects and act for you",
        pauses="Every connected AI app stops at once. The keys work again when you switch it on.",
        contributes=Contributes(account_sections=(Item("mcp.ai-apps", "AI apps", 20),)),
        settings=(
            Setting(
                "changes", "What AI apps may do", "yes",
                help="Holds for every AI app of everybody in the team, also those already connected.",
                choices=(
                    Choice("yes", "Look, and make changes when their person allows it"), Choice("no", "Only look"),
                ),
            ),
        ),
    )

    def register(self, app: FastAPI) -> None:
        app.include_router(api)
        app.include_router(address)
        app.include_router(sign_in)
