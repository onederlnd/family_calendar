"""FastAPI application: the wall display, the parent portal, and (later) phone views."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import PROJECT_ROOT, Settings, get_settings
from app.db import make_engine, make_session_factory
from app.deps import PortalLocked, redirect
from app.migrate import upgrade_database
from app.routes import events, portal, wall
from app.services import ensure_household

APP_DIR = PROJECT_ROOT / "app"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = make_engine(settings.database_url)
    session_factory = make_session_factory(engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        upgrade_database(settings.database_url)
        with session_factory() as db:
            ensure_household(db, settings)
        yield
        engine.dispose()

    app = FastAPI(title="Family Calendar", lifespan=lifespan)
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.templates = Jinja2Templates(directory=APP_DIR / "templates")
    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")

    @app.exception_handler(PortalLocked)
    async def _portal_locked(_request: Request, _exc: PortalLocked):
        return redirect("/portal/unlock")

    app.include_router(wall.router)
    app.include_router(portal.router)
    app.include_router(events.router)
    return app


app = create_app()
