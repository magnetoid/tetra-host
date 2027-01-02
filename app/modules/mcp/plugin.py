"""The tools themselves are in tetra_cli/tools/, one list for this address and `tetra mcp serve`."""

from app.modules.mcp.address import router as address
from app.modules.mcp.api import router as api
from app.modules.mcp.oauth import router as sign_in
from app.plugins import Choice, Contributes, Item, Plugin, PluginMeta, Setting

plugin = Plugin(
    PluginMeta(
        "mcp", "AI apps", "Connect Claude and other AI apps that look at projects and act for you",
        pauses="Every connected AI app stops at once. They work again when you switch it on.",
        contributes=Contributes(account_sections=(Item("mcp.ai-apps", "AI apps", 20, for_limited="any"),)),
        settings=(
            Setting(
                "changes", "What AI apps may do", "yes",
                help="Holds for every AI app of everybody in the team, also those already connected.",
                choices=(
                    Choice("yes", "Look, and make changes when their person allows it"), Choice("no", "Only look"),
                ),
            ),
        ),
    ),
    api,
    address,
    sign_in,
)
