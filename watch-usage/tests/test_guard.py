import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from guard import run, wait_until_ready
from usage import Usage, UsageUnavailable, Window


class HoldTest(unittest.IsolatedAsyncioTestCase):
    def test_weekly_cutoff_and_five_hour_threshold(self):
        now = 1_800_000_000
        six_hours = 6 * 60 * 60
        five_hour = Window(95, now + 60)
        self.assertEqual(Usage(five_hour, Window(97, now + six_hours)).holds(now), {"5-hour": now + 60})
        self.assertEqual(Usage(Window(94.99, now + 60), Window(97, now + six_hours - 1)).holds(now),
                         {"weekly": now + six_hours - 1})
        self.assertFalse(Usage(None, Window(100, now - 1)).holds(now))
        self.assertFalse(Usage(None, Window(96.99, now + 60)).holds(now))

    async def test_resume_requires_fresh_usage_after_reset_and_backoff(self):
        now = 1_800_000_000
        reset = now + 1
        stale = Usage(None, Window(97, reset + 0.540462))
        fresh = Usage(None, Window(1, reset + 7 * 24 * 60 * 60))
        reads = iter((UsageUnavailable("throttled", retry_after=90), stale, fresh))
        sleeps = []

        class Source:
            async def read(self):
                snapshot = next(reads)
                if isinstance(snapshot, Exception):
                    raise snapshot
                return snapshot

        async def sleep(seconds):
            nonlocal now
            sleeps.append(seconds)
            now += seconds

        with patch("guard.time.time", side_effect=lambda: now), patch("guard.asyncio.sleep", sleep):
            self.assertEqual(await wait_until_ready(Source(), 60, {"weekly": reset}), fresh)
        self.assertEqual(sleeps, [11, 90, 60])


@unittest.skipUnless(os.name == "posix", "requires POSIX process sessions")
class ResumeTest(unittest.IsolatedAsyncioTestCase):
    async def test_resumes_same_session_and_stops_owned_children_across_four_windows(self):
        session = str(uuid.uuid4())
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            log = directory / "runs.jsonl"
            cli = directory / "codex"
            cli.write_text(f"#!{sys.executable}\n" + textwrap.dedent("""
                import json, os, signal, subprocess, sys, time
                from pathlib import Path

                log = Path(os.environ["WATCH_USAGE_TEST_LOG"])
                session = os.environ["WATCH_USAGE_TEST_SESSION"]
                run = len(log.read_text().splitlines()) if log.exists() else 0
                print(json.dumps({"type": "thread.started", "thread_id": session}), flush=True)
                signal.signal(signal.SIGINT, lambda *_: sys.exit(130))
                prompt = sys.stdin.read()
                pid = None
                if run < 4:
                    child = subprocess.Popen(
                        [sys.executable, "-c", "import time; time.sleep(60)"],
                        start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                    pid = child.pid
                with log.open("a") as output:
                    print(json.dumps([sys.argv[1:], prompt, pid]), file=output)
                if pid is not None:
                    time.sleep(60)
            """))
            cli.chmod(0o700)

            def runs():
                if not log.exists():
                    return []
                return [json.loads(line) for line in log.read_text().splitlines()]

            seen = set()
            self_test = self

            class Source:
                async def read(self):
                    history = runs()
                    if history and len(history) not in seen:
                        seen.add(len(history))
                        return Usage(Window(95, time.time() - 1), None)
                    if history:
                        pid = history[-1][2]
                        state = subprocess.run(["ps", "-p", str(pid), "-o", "stat="], text=True,
                                               capture_output=True).stdout.strip()
                        self_test.assertTrue(not state or state.startswith("Z"), state)
                    return Usage(Window(1, time.time() + 60), None)

            arguments = argparse.Namespace(provider="codex", resume=None, model=None, claude_mode=None,
                                           poll_seconds=0.15, task="Finish the test task.")
            with patch.dict(os.environ, PATH=f"{temp}{os.pathsep}{os.environ['PATH']}",
                            WATCH_USAGE_TEST_LOG=str(log), WATCH_USAGE_TEST_SESSION=session):
                self.assertEqual(await asyncio.wait_for(run(arguments, Source()), 15), 0)

            history = runs()
            self.assertEqual(len(history), 5)
            self.assertEqual(history[0][0], ["exec", "--json", "-"])
            for command, prompt, _ in history[1:]:
                self.assertEqual(command, ["exec", "resume", "--json", session, "-"])
                self.assertIn("Continue from the saved checkpoint", prompt)
