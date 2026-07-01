import logging
import pathlib

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.routes import ai_assistant, auth, brands, campaigns, drafts, slack_actions, test_harness, webhooks
logging.basicConfig(level=settings.log_level)

app = FastAPI(
    title="Email Marketing Master Agent",
    description="Multi-brand: Apollo + Clay + Smartlead + Claude with Slack approval and magic-link auth",
    version="0.2.0",
)

app.include_router(auth.router, prefix="/auth", tags=["auth"])
app.include_router(brands.router, prefix="/brands", tags=["brands"])
app.include_router(drafts.router, prefix="/drafts", tags=["drafts"])
app.include_router(webhooks.router, prefix="/webhooks", tags=["webhooks"])
app.include_router(slack_actions.router, prefix="/slack", tags=["slack"])
app.include_router(campaigns.router, prefix="/campaigns", tags=["campaigns"])
app.include_router(test_harness.router, prefix="/test", tags=["test"])
app.include_router(ai_assistant.router, prefix="/ai", tags=["ai"])


@app.get("/health")
def health():
    return {"status": "ok", "env": settings.app_env}


# ============================================================
# Dashboard (static files)
# ============================================================
DASHBOARD_DIR = pathlib.Path(__file__).parent.parent / "dashboard"

if DASHBOARD_DIR.exists():
    # Serve the dashboard at /app (so / can redirect appropriately)
    app.mount("/app", StaticFiles(directory=str(DASHBOARD_DIR), html=True), name="dashboard")

    @app.get("/")
    def root():
        """After /auth/verify redirects to /, we serve the dashboard entry."""
        return FileResponse(str(DASHBOARD_DIR / "index.html"))
