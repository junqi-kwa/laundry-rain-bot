#!/usr/bin/env python3
"""
Laundry Rain Reminder Bot
==========================
Posts to a Telegram group when rain is forecasted within 60 min
for your configured location in Singapore.

Source: Tomorrow.io (minutely nowcast, 10-min polling)
If Tomorrow.io fails, silently skips and retries next poll.

Alert logic:
  - Daytime only: 8am–5pm SGT
  - One alert per rain session
  - Re-arms after 30 min of clear sky
  - Polls every 10 min

Setup:
  pip install "python-telegram-bot==21.*" httpx apscheduler python-dotenv
  cp .env.example .env
  python bot.py
"""

import os
import asyncio
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from dotenv import load_dotenv
from telegram import Bot
from telegram.error import TelegramError
from apscheduler.schedulers.asyncio import AsyncIOScheduler

load_dotenv()

# ─── CONFIG ────────────────────────────────────────────────────────────────────

BOT_TOKEN    = os.getenv("BOT_TOKEN", "")
TOMORROW_KEY = os.getenv("TOMORROW_API_KEY", "")
CHANNEL_ID   = os.getenv("CHANNEL_ID", "")

LAT = 0.0000   # replace with your latitude
LON = 0.0000   # replace with your longitude

POLL_INTERVAL_SEC  = 600   # 10 minutes
RAIN_LOOKAHEAD_MIN = 60    # forecast window
ALERT_START_HOUR   = 8     # 8am SGT
ALERT_END_HOUR     = 17    # 5pm SGT (exclusive)
REARM_CLEAR_MIN    = 30    # clear sky duration before re-arming
SGT                = ZoneInfo("Asia/Singapore")

logging.basicConfig(format="%(asctime)s | %(levelname)s | %(message)s", level=logging.INFO)
logger = logging.getLogger("rain_bot")


# ─── SESSION STATE ─────────────────────────────────────────────────────────────

class RainSession:
    ARMED    = "ARMED"
    ALERTED  = "ALERTED"
    CLEARING = "CLEARING"

    def __init__(self):
        self.state       = self.ARMED
        self.clear_since: datetime | None = None

    def on_rain(self) -> bool:
        """Returns True if alert should fire."""
        if self.state == self.ARMED:
            self.state       = self.ALERTED
            self.clear_since = None
            logger.info("State: ARMED → ALERTED (firing alert)")
            return True
        elif self.state == self.CLEARING:
            self.state       = self.ALERTED
            self.clear_since = None
            logger.info("State: CLEARING → ALERTED (rain returned, no new alert)")
        return False

    def on_clear(self, now: datetime) -> None:
        if self.state == self.ALERTED:
            self.state       = self.CLEARING
            self.clear_since = now
            logger.info("State: ALERTED → CLEARING")
        elif self.state == self.CLEARING:
            elapsed = (now - self.clear_since).total_seconds() / 60
            if elapsed >= REARM_CLEAR_MIN:
                self.state       = self.ARMED
                self.clear_since = None
                logger.info(f"State: CLEARING → ARMED ({elapsed:.0f} min clear)")

    def status(self) -> str:
        if self.state == self.CLEARING:
            elapsed = (datetime.now(SGT) - self.clear_since).seconds // 60
            return f"CLEARING ({elapsed}min elapsed / {REARM_CLEAR_MIN}min needed)"
        return self.state


session = RainSession()


# ─── RAIN CLASSIFICATION ───────────────────────────────────────────────────────

RAIN_LEVELS = [
    (30.0, "Very Heavy / Thunderstorm", "🌩", "🌩 雷阵雨！快收快收！"),
    (10.0, "Heavy Rain",                "⛈", "⛈ 大雨！赶紧收衣服！"),
    (2.5,  "Moderate Rain",             "🌧", "🌧 要下雨了，快收衣服！"),
    (0.1,  "Light Rain",                "🌦", "🌦 小雨，收衣服吧～"),
    (0.0,  "Clear",                     "☀️", None),
]

def classify(mm_per_hour: float) -> dict:
    for threshold, label, emoji, message in RAIN_LEVELS:
        if mm_per_hour >= threshold:
            return {"mm": mm_per_hour, "label": label, "emoji": emoji,
                    "msg": message, "alert": message is not None}
    return {"mm": 0, "label": "Clear", "emoji": "☀️", "msg": None, "alert": False}


# ─── TOMORROW.IO ───────────────────────────────────────────────────────────────

async def fetch_tomorrow() -> float | None:
    """
    Returns max precipitation intensity (mm/h) over next RAIN_LOOKAHEAD_MIN.
    Returns None on any failure — bot silently skips that poll.
    Free tier: 500 calls/day, 25/hour. At 10-min polling: 144/day.
    """
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(
                "https://api.tomorrow.io/v4/timelines",
                params={
                    "location":  f"{LAT},{LON}",
                    "fields":    "precipitationIntensity",
                    "timesteps": "1m",
                    "units":     "metric",
                    "apikey":    TOMORROW_KEY,
                },
                timeout=10,
            )
            r.raise_for_status()

        intervals = r.json().get("data", {}).get("timelines", [{}])[0].get("intervals", [])
        now       = datetime.now(SGT)
        cutoff    = now + timedelta(minutes=RAIN_LOOKAHEAD_MIN)
        max_val   = 0.0

        for iv in intervals:
            try:
                t = datetime.fromisoformat(iv["startTime"].replace("Z", "+00:00")).astimezone(SGT)
            except (KeyError, ValueError):
                continue
            if t > cutoff:
                break
            max_val = max(max_val, iv.get("values", {}).get("precipitationIntensity") or 0.0)

        logger.info(f"Tomorrow.io → {max_val:.2f} mm/h over next {RAIN_LOOKAHEAD_MIN} min")
        return max_val

    except Exception as e:
        logger.warning(f"Tomorrow.io failed — skipping poll: {e}")
        return None


# ─── ALERT SENDER ─────────────────────────────────────────────────────────────

async def send_alert(bot: Bot, rain: dict, now: datetime) -> None:
    time_str = now.strftime("%I:%M %p")
    text     = f"{rain['msg']}\n\n_📍 YOUR_LOCATION · {time_str}_"
    try:
        await bot.send_message(chat_id=CHANNEL_ID, text=text, parse_mode="Markdown")
        logger.info(f"Alert sent: {rain['label']} ({rain['mm']:.1f} mm/h)")
    except TelegramError as e:
        logger.error(f"Telegram send failed: {e}")


# ─── MAIN POLL ─────────────────────────────────────────────────────────────────

async def check_and_alert(bot: Bot) -> None:
    now = datetime.now(SGT)

    if not (ALERT_START_HOUR <= now.hour < ALERT_END_HOUR):
        logger.info(f"Outside alert hours ({now.strftime('%H:%M')} SGT) — skipping.")
        return

    mm_per_hour = await fetch_tomorrow()

    if mm_per_hour is None:
        return

    rain = classify(mm_per_hour)

    if rain["alert"]:
        if session.on_rain():
            await send_alert(bot, rain, now)
    else:
        session.on_clear(now)

    logger.info(f"Session: {session.status()} | {mm_per_hour:.2f} mm/h")


# ─── ENTRY POINT ───────────────────────────────────────────────────────────────

async def main() -> None:
    if not BOT_TOKEN:
        raise ValueError("BOT_TOKEN not set.")
    if not CHANNEL_ID:
        raise ValueError("CHANNEL_ID not set.")
    if not TOMORROW_KEY:
        raise ValueError("TOMORROW_API_KEY not set.")

    bot = Bot(token=BOT_TOKEN)
    me  = await bot.get_me()
    logger.info(f"Bot: @{me.username} | Channel: {CHANNEL_ID}")
    logger.info(f"Poll: every {POLL_INTERVAL_SEC//60} min | Hours: {ALERT_START_HOUR:02d}:00–{ALERT_END_HOUR:02d}:00 SGT | Re-arm: {REARM_CLEAR_MIN} min")

    await check_and_alert(bot)

    scheduler = AsyncIOScheduler(timezone=SGT)
    scheduler.add_job(check_and_alert, trigger="interval", seconds=POLL_INTERVAL_SEC,
                      args=[bot], id="rain_check", max_instances=1)
    scheduler.start()
    logger.info("Running. Ctrl+C to stop.")

    try:
        while True:
            await asyncio.sleep(60)
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot stopped.")
        scheduler.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
