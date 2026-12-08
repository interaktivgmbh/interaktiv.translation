from typing import Optional

import plone.api as api
from Products.GenericSetup.tool import SetupTool


# noinspection PyUnusedLocal
def upgrade(site_setup: Optional[SetupTool] = None) -> None:
    """Lets the style profile ID and the context be stored empty; the registry step keeps what is stored."""
    setup_tool = site_setup or api.portal.get_tool("portal_setup")
    setup_tool.runImportStepFromProfile(
        "profile-interaktiv.translation:default", "plone.app.registry", run_dependencies=False
    )
