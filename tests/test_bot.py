"""Bot behaviour without Telegram: missed-scan catch-up and replies to unknown input."""

import asyncio
import types
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from jobagent import bot
from jobagent.config import Settings
from jobagent.db import Database

IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture
def jobbot(tmp_path):
    b = bot.JobBot(Settings(telegram_token="t", allowed_chat_id=1), Database(tmp_path / "t.db"))
    b.sent = []

    async def reply(update, text):
        b.sent.append(text)
    b._reply = reply
    return b


def scan_at(db, iso_utc):
    db.log_scan({"started_at": iso_utc, "finished_at": iso_utc, "fetched": 0, "new": 0, "passed": 0,
                 "flagged": 0, "rejected": 0, "scored": 0, "errors": {}})


def test_missed_morning_scan_detected(jobbot):
    ten_am = datetime(2026, 12, 10, 10, 0, tzinfo=IST)
    scan_at(jobbot.db, "2026-12-09T12:30:00+00:00")           # last scan: yesterday 6 pm IST
    assert jobbot.missed_scan_time(ten_am) == "09:00"


def test_no_catch_up_when_scan_already_ran_or_before_first_time(jobbot):
    scan_at(jobbot.db, "2026-12-10T03:31:00+00:00")           # 9:01 am IST today
    assert jobbot.missed_scan_time(datetime(2026, 12, 10, 10, 0, tzinfo=IST)) == ""
    assert jobbot.missed_scan_time(datetime(2026, 12, 11, 8, 0, tzinfo=IST)) == ""


def test_no_catch_up_when_paused(jobbot):
    jobbot.db.set_setting("paused", "1")
    assert jobbot.missed_scan_time(datetime(2026, 12, 10, 20, 0, tzinfo=IST)) == ""


def test_evening_scan_missed(jobbot):
    scan_at(jobbot.db, "2026-12-10T03:31:00+00:00")
    assert jobbot.missed_scan_time(datetime(2026, 12, 10, 19, 0, tzinfo=IST)) == "18:00"


@pytest.mark.parametrize("text,expect", [("/4082", "/job 4082"), ("/ 4082", "/job 4082"), ("4082", "/job 4082"),
                                         ("/jbo 12", "I don't know /jbo"), ("hello", "/help")])
def test_unknown_input_gets_a_hint(jobbot, text, expect):
    update = types.SimpleNamespace(effective_message=types.SimpleNamespace(text=text))
    asyncio.run(jobbot.on_unknown(update, None))
    assert expect in jobbot.sent[-1]
