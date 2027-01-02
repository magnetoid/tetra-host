"""Screens of what is planned, with invented examples. They read and change nothing, so there are no endpoints."""

from app.plugins import Contributes, Item, Plugin, PluginMeta

plugin = Plugin(
    PluginMeta(
        "previews",
        "Enterprise previews",
        "How planned screens will look, with invented examples. Nothing in them works yet",
        # Somebody who isn't told could take a rule on these screens for one that counts.
        audience="platform_admin",
        starts_off=True,
        contributes=Contributes(
            team_settings=(
                Item("previews.access", "Roles (preview)", 200),
                Item("previews.sign-in", "Sign-in rules (preview)", 201),
                Item("previews.alerts", "Alerts (preview)", 202),
                Item("previews.billing", "Billing (preview)", 203),
                Item("previews.company", "Company (preview)", 204),
            ),
            admin_sections=(
                Item("previews.recovery", "Recovery (preview)", 200),
                Item("previews.servers", "Servers (preview)", 201),
                Item("previews.resellers", "Resellers (preview)", 202),
                Item("previews.branding", "Branding (preview)", 203),
                Item("previews.availability", "Availability (preview)", 204),
            ),
            project_settings=(Item("previews.approvals", "Approvals (preview)", 200),),
            app_settings=(Item("previews.wordpress", "WordPress (preview)", 200),),
        ),
    ),
)
