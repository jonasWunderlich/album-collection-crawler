import datetime
import time

from musiccrawler.covers.download import failed_recently


def test_failed_cover_waits_for_retry_after_days():
    today = datetime.date.today()
    recent = {"status": "failed", "checked": (today - datetime.timedelta(days=5)).isoformat()}
    old = {"status": "failed", "checked": (today - datetime.timedelta(days=50)).isoformat()}
    assert failed_recently(recent, 45)
    assert not failed_recently(old, 45)
    assert not failed_recently(recent, 0)
    assert not failed_recently({"status": "success", "checked": today.isoformat()}, 45)
    assert not failed_recently({}, 45)


def test_old_entries_use_ctime_timestamp():
    yesterday = time.ctime(time.time() - 86400)
    assert failed_recently({"status": "failed", "timestamp": yesterday}, 45)
    assert not failed_recently({"status": "failed", "timestamp": "Mon Jan  1 10:00:00 2024"}, 45)
