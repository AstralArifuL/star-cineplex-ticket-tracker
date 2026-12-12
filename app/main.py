"""FastAPI app + background scheduler. Run with ONE worker so checks never double up."""
import hmac
import logging
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import notifier
from .config import load_settings
from .db import Database
from .monitor import run_check

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
settings = load_settings()
db = Database(settings.db_path)
scheduler = BackgroundScheduler(timezone=ZoneInfo(settings.timezone))
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def job():
    run_check(db, settings)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    tz = ZoneInfo(settings.timezone)
    scheduler.add_job(
        job, IntervalTrigger(minutes=settings.check_minutes, timezone=tz),
        id="check", max_instances=1, coalesce=True, misfire_grace_time=600,
        next_run_time=datetime.now(tz) + timedelta(seconds=10),  # first check shortly after boot
    )
    scheduler.start()
    yield
    scheduler.shutdown(wait=False)


app = FastAPI(title="Star Cineplex Ticket Tracker", lifespan=lifespan)


def require_admin(x_admin_token: str = Header(default="")):
    if not settings.admin_token:
        raise HTTPException(403, "Admin actions are disabled: set ADMIN_TOKEN on the server.")
    if not hmac.compare_digest(x_admin_token, settings.admin_token):
        raise HTTPException(401, "Wrong admin token.")


class EmailIn(BaseModel):
    email: str


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/api/status")
def status():
    branches = db.list_branches()
    last = db.last_check()
    j = scheduler.get_job("check")
    return {
        "movie": {
            "title": settings.movie_title,
            "poster_url": db.get_meta("poster_url"),
            "page_url": db.get_meta("page_url"),
            "found_on_site": db.get_meta("movie_found") == "1",
        },
        "any_live": any(b["status"] == "LIVE" for b in branches),
        "branches": branches,
        "last_checked": last["checked_at"] if last else None,
        "last_check_ok": bool(last["ok"]) if last else None,
        "last_check_message": last["message"] if last else None,
        "next_check": j.next_run_time.isoformat() if j and j.next_run_time else None,
        "interval_minutes": settings.check_minutes,
        "timezone": settings.timezone,
        "recipients_count": len(db.list_recipients()),
        "smtp_configured": settings.smtp_configured,
        "admin_enabled": bool(settings.admin_token),
        "notifications": [
            {**n, "recipient": _mask(n["recipient"])} for n in db.list_notifications()
        ],
    }


def _mask(email: str) -> str:
    name, _, dom = email.partition("@")
    return (name[:2] + "***@" + dom) if name else email


@app.get("/api/recipients", dependencies=[Depends(require_admin)])
def recipients():
    return {"emails": db.list_recipients()}


@app.post("/api/recipients", dependencies=[Depends(require_admin)])
def add_recipient(body: EmailIn):
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "That does not look like an email address.")
    added = db.add_recipient(email)
    return {"added": added, "emails": db.list_recipients()}


@app.delete("/api/recipients/{email}", dependencies=[Depends(require_admin)])
def remove_recipient(email: str):
    db.remove_recipient(email)
    return {"emails": db.list_recipients()}


@app.post("/api/check-now", dependencies=[Depends(require_admin)])
def check_now():
    return run_check(db, settings)


@app.post("/api/test-email", dependencies=[Depends(require_admin)])
def test_email(body: EmailIn):
    try:
        notifier.send_test(settings, body.email.strip())
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Email failed: {e}")
    return {"sent": True}


app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
def index():
    return FileResponse("static/index.html")
