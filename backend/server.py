"""ShowUpAI — slim FastAPI app factory. Routes live in routes_*.py."""
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from config import CORS_ORIGINS
from database import client, scheduler
from routes_webinars import router as webinars_router, limiter as web_limiter, resume_stuck_generations
from routes_auth import router as auth_router
from routes_settings import router as settings_router
from routes_delivery import router as delivery_router, scheduler_tick
from routes_blog import router as blog_router
from routes_gsc import router as gsc_router
from routes_blog import publish_due
from routes_social import router as social_router
from routes_leads import router as leads_router
from routes_attendance import router as attendance_router
from routes_contacts import router as contacts_router
import attendance
import social
import pseo
import seo_autopilot
import trial_emails
# Growth Engine — isolated module, own queue + collections + /api/growth routes
from growth_engine.routes import router as growth_router
from billing import router as billing_router
from routes_brand import router as brand_router
from routes_zernio import router as zernio_router
from routes_clients import router as clients_router, public_router as connect_router
from growth_engine import scheduler as growth_scheduler
from datetime import datetime, timedelta, timezone

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("showup")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await attendance.ensure_indexes(client)
    scheduler.add_job(scheduler_tick, "interval", minutes=1, id="touch-tick", replace_existing=True)
    # Blog: publish scheduled posts (and seed hand-written ones) every 10 minutes
    scheduler.add_job(publish_due, "interval", minutes=10, id="blog-publish-due", replace_existing=True,
                      coalesce=True, next_run_time=datetime.now(timezone.utc))
    # Social autopilot: generate the day's posts at 07:00 IST, post approved ones every 5 minutes
    scheduler.add_job(social.generate_daily, "cron", hour=1, minute=30, id="social-daily",
                      replace_existing=True, misfire_grace_time=6 * 3600, coalesce=True)
    scheduler.add_job(social.post_due, "interval", minutes=5, id="social-post-due", replace_existing=True, coalesce=True)
    # Programmatic SEO: at 03:30 UTC (09:00 IST) on publish days, queue trending keywords and draft the day's posts
    scheduler.add_job(pseo.daily_run, "cron", hour=3, minute=30, id="pseo-daily",
                      replace_existing=True, misfire_grace_time=6 * 3600, coalesce=True)
    # ...and catch up if nothing is published or scheduled today: on startup (2 min delay so the app finishes
    # booting) and again at 06:30 UTC (12:00 IST) in case the 09:00 IST draft failed the quality gate
    scheduler.add_job(pseo.catch_up, "date", id="pseo-catch-up", replace_existing=True,
                      run_date=datetime.now(timezone.utc) + timedelta(minutes=2))
    # 12:00, 15:00 and 18:00 IST, so a failed catch-up gets two more chances the same day
    scheduler.add_job(pseo.catch_up, "cron", hour="6,9,12", minute=30, id="pseo-catch-up-daily",
                      replace_existing=True, misfire_grace_time=6 * 3600, coalesce=True)
    # SEO autopilot: weekly Search Console sync (Wed 13:00 IST), daily rewrite of striking-distance posts
    # (13:15 IST, after the sync) so the rewrite uses this week's numbers. No-ops until the GSC key is set.
    scheduler.add_job(seo_autopilot.sync, "cron", day_of_week="wed", hour=7, minute=30, id="seo-autopilot-sync",
                      replace_existing=True, misfire_grace_time=12 * 3600, coalesce=True)
    scheduler.add_job(seo_autopilot.refresh, "cron", hour=7, minute=45, id="seo-autopilot-refresh",
                      replace_existing=True, misfire_grace_time=6 * 3600, coalesce=True)
    # Webinar copy cut off by a restart or deploy: write it again (1 min after boot)
    scheduler.add_job(resume_stuck_generations, "date", id="webinar-copy-resume", replace_existing=True,
                      run_date=datetime.now(timezone.utc) + timedelta(minutes=1))
    # Trial lifecycle emails (welcome, nudge, trial ending/ended), every 30 minutes
    scheduler.add_job(trial_emails.run, "interval", minutes=30, id="trial-emails", replace_existing=True,
                      coalesce=True, next_run_time=datetime.now(timezone.utc) + timedelta(minutes=3))
    # Growth Engine: own daily draft job + own dispatch tick (approval-gated)
    growth_scheduler.register()
    scheduler.start()
    logger.info("Scheduler started")
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)
        client.close()
        logger.info("Scheduler stopped")


app = FastAPI(title="ShowUpAI API", lifespan=lifespan)
app.state.limiter = web_limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(webinars_router)
app.include_router(settings_router)
app.include_router(delivery_router)
app.include_router(attendance_router)
app.include_router(contacts_router)
app.include_router(blog_router)
app.include_router(gsc_router)
app.include_router(social_router)
app.include_router(growth_router)
app.include_router(billing_router)
app.include_router(brand_router)
app.include_router(zernio_router)
app.include_router(leads_router)
app.include_router(clients_router)
app.include_router(connect_router)
app.include_router(trial_emails.router)


@app.get("/api/")
async def root():
    return {"app": "ShowUpAI", "ok": True}


@app.api_route("/health", methods=["GET", "HEAD"])
async def health():
    """Health check endpoint — supports GET and HEAD for UptimeRobot."""
    return {"status": "ok", "service": "showup-ai"}
