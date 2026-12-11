"""FastAPI application: the wall display and (later) the phone views and parent portal."""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import PROJECT_ROOT, Settings, get_settings
from app.db import make_engine, make_session_factory, session_dependency
from app.migrate import upgrade_database
from app.models import Household

APP_DIR = PROJECT_ROOT / "app"


def ensure_household(session: Session, settings: Settings) -> Household:
    household = session.scalars(select(Household)).first()
    if household is None:
        household = Household(name=settings.household_name, timezone=settings.timezone)
        session.add(household)
        session.commit()
    return household


def week_days(tz_name: str) -> list[dict]:
    """The next 7 days starting today, in the household's timezone."""
    today = datetime.now(ZoneInfo(tz_name)).date()
    return [
        {
            "date": d,
            "weekday": d.strftime("%a"),
            "day": d.day,
            "is_today": d == today,
        }
        for d in (today + timedelta(days=i) for i in range(7))
    ]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = make_engine(settings.database_url)
    session_factory = make_session_factory(engine)
    get_db = session_dependency(session_factory)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        upgrade_database(settings.database_url)
        with session_factory() as session:
            ensure_household(session, settings)
        yield
        engine.dispose()

    app = FastAPI(title="Family Calendar", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    templates = Jinja2Templates(directory=APP_DIR / "templates")

    @app.get("/", response_class=HTMLResponse)
    def wall(request: Request, db: Session = Depends(get_db)):
        household = ensure_household(db, settings)
        return templates.TemplateResponse(
            request,
            "wall.html",
            {"household": household, "days": week_days(household.timezone)},
        )

    @app.get("/healthz")
    def healthz(db: Session = Depends(get_db)):
        db.execute(text("SELECT 1"))
        return {"status": "ok"}

    return app


app = create_app()
