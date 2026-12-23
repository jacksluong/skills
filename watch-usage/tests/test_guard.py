import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from guard import Watcher, report, stay_awake, wait, wait_until_ready, watch
from usage import (TokenRejected, Usage, UsageError, UsageUnavailable, Window, claude_snapshot,
                   claude_token)

NOW = 1_800_000_000


class Source:
    def __init__(self, *reads):
        self.reads = iter(reads)

    async def read(self):
        snapshot = next(self.reads)
        if isinstance(snapshot, Exception):
            raise snapshot
        return snapshot


class Clock:
    def __init__(self):
        self.now = NOW
        self.sleeps = []

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    async def run(self, coroutine):
        with patch("guard.time.time", side_effect=lambda: self.now), patch("guard.asyncio.sleep", self.sleep):
            return await coroutine


def arguments(command, **options):
    values = dict(command=command, provider="claude", poll_seconds=None, max_minutes=110, reset=None)
    return SimpleNamespace(**(values | options))


class HoldTest(unittest.TestCase):
    def test_weekly_cutoff_and_five_hour_threshold(self):
        six_hours = 6 * 60 * 60
        five_hour = Window(95, NOW + 60)
        self.assertEqual(Usage(five_hour, Window(97, NOW + six_hours)).holds(NOW), {"5-hour": NOW + 60})
        self.assertEqual(Usage(Window(94.99, NOW + 60), Window(97, NOW + six_hours - 1)).holds(NOW),
                         {"weekly": NOW + six_hours - 1})
        self.assertFalse(Usage(None, Window(100, NOW - 1)).holds(NOW))
        self.assertFalse(Usage(None, Window(96.99, NOW + 60)).holds(NOW))

        self.assertEqual(Usage(Window(90, NOW + 60), None).holds(NOW, margin=5), {"5-hour": NOW + 60})
        self.assertFalse(Usage(None, Window(99, None)).holds(NOW))


class WaitTest(unittest.IsolatedAsyncioTestCase):
    async def wait(self, holds, *reads, failures=0, deadline=float("inf")):
        clock = Clock()
        watcher = Watcher(Source(*reads), 60)
        watcher.failures = failures
        watcher.error = UsageUnavailable("down") if failures else None
        result = await clock.run(wait_until_ready(watcher, holds, deadline))
        return result, clock.sleeps, watcher

    async def test_resume_requires_fresh_usage_after_reset(self):
        fresh = Usage(None, Window(1, 1_900_000_000))
        stale = Usage(None, Window(97, NOW + 1.540462))
        result, sleeps, watcher = await self.wait({"weekly": NOW + 1}, stale, fresh)
        self.assertEqual((result, sleeps, watcher.last), ({}, [11, 60], fresh))

    async def test_failed_read_after_known_reset_continues(self):
        result, sleeps, _ = await self.wait({"5-hour": NOW + 1}, UsageUnavailable("down"))
        self.assertEqual((result, sleeps), ({}, [11]))

    async def test_unconfirmed_hold_rechecks_before_reset(self):
        fresh = Usage(Window(50, NOW + 3600), None)
        result, sleeps, _ = await self.wait({"5-hour": NOW + 3600}, fresh, failures=1)
        self.assertEqual((result, sleeps), ({}, [60]))

    async def test_unknown_reset_backs_off_until_a_read_succeeds(self):
        fresh = Usage(Window(1, 1_900_000_000), None)
        result, sleeps, _ = await self.wait({"usage limit": None},
                                            UsageUnavailable("throttled", retry_after=90), UsageError("bad"), fresh)
        self.assertEqual((result, sleeps), ({}, [60, 60, 30, 60, 60]))

    async def test_stops_at_the_deadline_before_a_later_reset(self):
        holds = {"5-hour": NOW + 4 * 60 * 60}
        result, sleeps, _ = await self.wait(holds, deadline=NOW + 110 * 60)
        self.assertEqual((result, sum(sleeps)), (holds, 110 * 60))

    async def test_wait_reports_ready_without_a_hold(self):
        clock = Clock()
        watcher = Watcher(Source(Usage(Window(10, NOW + 60), None)), 60)
        self.assertEqual(await clock.run(wait(watcher, NOW + 600)), {})
        self.assertEqual(clock.sleeps, [])

    async def test_wait_uses_the_known_reset_when_usage_cannot_be_read(self):
        clock = Clock()
        watcher = Watcher(Source(UsageUnavailable("down"), UsageUnavailable("down")), 60)
        self.assertEqual(await clock.run(wait(watcher, NOW + 600, reset=NOW + 30)), {})
        self.assertEqual(clock.sleeps, [60])


class WatchTest(unittest.IsolatedAsyncioTestCase):
    async def test_checks_more_often_as_usage_rises(self):
        clock = Clock()
        reset = NOW + 4 * 60 * 60
        reads = [Usage(Window(percent, reset), None) for percent in (69.9, 70, 84.9, 85, 95)]
        self.assertEqual(await clock.run(watch(Watcher(Source(*reads)), NOW + 6600)), {"5-hour": reset})
        self.assertEqual(clock.sleeps, [600, 300, 300, 120])

    async def test_weekly_usage_sets_the_interval_only_near_its_reset(self):
        clock = Clock()
        reset = NOW + 6 * 60 * 60 + 599
        reads = [Usage(Window(10, NOW + 3600), Window(percent, reset)) for percent in (90, 90, 97)]
        self.assertEqual(await clock.run(watch(Watcher(Source(*reads)), NOW + 6600)), {"weekly": reset})
        self.assertEqual(clock.sleeps, [600, 120])

    async def test_failed_reads_back_off_from_the_current_interval(self):
        clock = Clock()
        reset = NOW + 3 * 60 * 60
        down = UsageUnavailable("down")
        watcher = Watcher(Source(down, down, Usage(Window(50, reset), None), down, down,
                                 Usage(Window(95, reset), None)))
        self.assertEqual(await clock.run(watch(watcher, NOW + 6600)), {"5-hour": reset})
        self.assertEqual(clock.sleeps, [120, 240, 600, 600, 900])

    async def test_pauses_at_the_threshold(self):
        clock = Clock()
        reset = NOW + 3600
        watcher = Watcher(Source(Usage(Window(50, reset), None), Usage(Window(95, reset), None)), 60)
        self.assertEqual(await clock.run(watch(watcher, NOW + 600)), {"5-hour": reset})
        self.assertEqual(clock.sleeps, [60])

    async def test_rearms_at_the_deadline(self):
        clock = Clock()
        low = Usage(Window(50, NOW + 3600), None)
        watcher = Watcher(Source(low, low, low), 60)
        self.assertEqual(await clock.run(watch(watcher, NOW + 150)), {})
        self.assertEqual(clock.sleeps, [60, 60, 30])

    async def test_failed_reads_keep_watching_unless_near_limit(self):
        clock = Clock()
        reset = NOW + 3600
        watcher = Watcher(Source(UsageUnavailable("down"), UsageError("bad"), Usage(Window(96, reset), None)), 60)
        watcher.last = Usage(Window(50, reset), None)
        self.assertEqual(await clock.run(watch(watcher, NOW + 3600)), {"5-hour": reset})
        self.assertEqual(clock.sleeps, [60, 120])

        watcher = Watcher(Source(UsageUnavailable("down")), 60)
        watcher.last = Usage(Window(91, reset), None)
        self.assertEqual(await clock.run(watch(watcher, NOW + 3600)), {"5-hour": reset})


class ReportTest(unittest.TestCase):
    def watcher(self, last=None, error=None):
        watcher = Watcher(None, 60)
        watcher.last = last
        if error:
            watcher.error, watcher.failures = error, 1
        return watcher

    def test_pause_names_the_wait_command_with_the_reset(self):
        reset = NOW + 3600.5
        text = report(arguments("watch", poll_seconds=30), {"5-hour": reset},
                      self.watcher(Usage(Window(95, reset), None)))
        self.assertTrue(text.startswith("watch-usage: PAUSE until "))
        self.assertIn("Usage: 5-hour 95%", text)
        self.assertIn(f"guard.py wait claude --poll-seconds 30 --reset {NOW + 3601}` in the background", text)
        self.assertIn("TaskStop", text)

    def test_other_outcomes_name_the_next_command(self):
        usage = Usage(Window(40, NOW + 3600), None)
        rearm = report(arguments("watch"), {}, self.watcher(usage))
        self.assertTrue(rearm.startswith("watch-usage: REARM."))
        self.assertIn("guard.py watch claude` in the background again", rearm)

        ready = report(arguments("wait"), {}, self.watcher(usage))
        self.assertTrue(ready.startswith("watch-usage: READY."))
        self.assertIn("SendMessage", ready)
        self.assertIn("guard.py watch claude` in the background", ready)

        waiting = report(arguments("wait"), {"usage limit": None}, self.watcher(error=UsageUnavailable("down")))
        self.assertTrue(waiting.startswith("watch-usage: WAITING with an unknown reset time (usage limit)."))
        self.assertIn("Usage could not be read: down", waiting)
        self.assertIn("guard.py wait claude` in the background again", waiting)


class CommandTest(unittest.TestCase):
    def test_caffeinate_follows_the_guard_process_on_macos(self):
        with patch("guard.sys.platform", "darwin"), patch("guard.shutil.which", return_value="/usr/bin/caffeinate"), \
                patch("guard.subprocess.Popen") as popen:
            stay_awake()
        self.assertEqual(popen.call_args.args[0], ["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])

        with patch("guard.sys.platform", "linux"), patch("guard.subprocess.Popen") as popen:
            stay_awake()
        popen.assert_not_called()

    def test_rejects_polling_outside_the_allowed_range(self):
        result = subprocess.run([sys.executable, str(SCRIPTS / "guard.py"), "watch", "claude", "--poll-seconds", "5"],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--poll-seconds must be between 30 and 300", result.stderr)


class ClaudeUsageTest(unittest.TestCase):
    def test_snapshot_uses_percent_and_allows_empty_windows(self):
        usage = claude_snapshot({"five_hour": {"utilization": 12.0, "resets_at": "2026-11-22T02:30:00+00:00"},
                                 "seven_day": {"utilization": None, "resets_at": None}})
        reset = datetime(2026, 11, 22, 2, 30, tzinfo=timezone.utc).timestamp()
        self.assertEqual(usage, Usage(Window(12.0, reset), None))
        with self.assertRaises(UsageError):
            claude_snapshot({"five_hour": None})

    def test_token_comes_from_credentials_file_and_expires(self):
        with tempfile.TemporaryDirectory() as temp, patch("usage.sys.platform", "linux"), \
                patch.dict(os.environ, CLAUDE_CONFIG_DIR=temp):
            with self.assertRaises(TokenRejected):
                claude_token()
            credentials = Path(temp) / ".credentials.json"
            for expires, expected in ((time.time() + 3600, "token"), (time.time() - 1, None)):
                credentials.write_text(json.dumps({"claudeAiOauth": {"accessToken": "token",
                                                                      "expiresAt": expires * 1000}}))
                if expected:
                    self.assertEqual(claude_token(), expected)
                else:
                    with self.assertRaises(TokenRejected):
                        claude_token()
