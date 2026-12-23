#!/usr/bin/env python3

import argparse
import asyncio
import math
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from usage import ClaudeUsage, CodexUsage, UsageError, local_time


POLL_SECONDS = ((70, 600), (85, 300))
MIN_POLL_SECONDS = 120
SLEEP_SECONDS = 60
DEFAULT_MAX_MINUTES = 110
RESET_GRACE_SECONDS = 10
NEAR_MARGIN = 5
MAX_RETRY_SECONDS = 900


def log(message):
    print(f"watch-usage: {message}", file=sys.stderr, flush=True)


def stay_awake():
    if sys.platform == "darwin" and (caffeinate := shutil.which("caffeinate")):
        subprocess.Popen([caffeinate, "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


async def sleep_until(timestamp):
    while (remaining := timestamp - time.time()) > 0:
        await asyncio.sleep(min(remaining, SLEEP_SECONDS))


class Watcher:
    def __init__(self, source, fixed_interval=None):
        self.source = source
        self.fixed_interval = fixed_interval
        self.last = None
        self.error = None
        self.failures = 0

    @property
    def interval(self):
        if self.fixed_interval is not None:
            return self.fixed_interval
        if self.last is None:
            return MIN_POLL_SECONDS
        percent = self.last.highest_percent(time.time())
        return next((seconds for limit, seconds in POLL_SECONDS if percent < limit), MIN_POLL_SECONDS)

    async def read(self):
        try:
            self.last = await self.source.read()
        except UsageError as error:
            self.error = error
            self.failures += 1
            raise
        self.failures = 0
        return self.last

    def retry_delay(self):
        backoff = min(MAX_RETRY_SECONDS, self.interval * 2 ** min(self.failures - 1, 5))
        return max(getattr(self.error, "retry_after", 0), backoff)

    def near_holds(self, now):
        if self.last is None:
            return {}
        return {name: reset for name, reset in self.last.holds(now, margin=NEAR_MARGIN).items()
                if reset is not None and reset > now}


async def watch(watcher, deadline):
    while True:
        try:
            usage = await watcher.read()
        except UsageError as error:
            if holds := watcher.near_holds(time.time()):
                log(f"{error} The last reading was near the limit.")
                return holds
            delay = watcher.retry_delay()
            log(f"{error} Next check at {local_time(time.time() + delay)}.")
        else:
            if holds := usage.holds(time.time()):
                return holds
            delay = watcher.interval
        if time.time() + delay >= deadline:
            await sleep_until(deadline)
            return {}
        await asyncio.sleep(delay)


async def wait_until_ready(watcher, holds, deadline=math.inf):
    while True:
        now = time.time()
        resets = [reset for reset in holds.values() if reset is not None]
        if watcher.failures:
            check_at = now + watcher.retry_delay()
        elif resets and max(resets) > now:
            check_at = max(resets) + RESET_GRACE_SECONDS
        else:
            check_at = now + watcher.interval
        if check_at > deadline:
            await sleep_until(deadline)
            return holds
        log(f"Waiting for {' and '.join(holds)}. Next check at {local_time(check_at)}.")
        await sleep_until(check_at)
        try:
            usage = await watcher.read()
        except UsageError as error:
            if resets and len(resets) == len(holds) and max(resets) <= time.time():
                log(f"{error} Continuing because the reset time has passed.")
                return {}
            log(str(error))
            continue
        holds = usage.holds(time.time(), waiting_for_weekly="weekly" in holds)
        if not holds:
            return {}


async def wait(watcher, deadline, reset=None):
    try:
        holds = (await watcher.read()).holds(time.time())
    except UsageError as error:
        log(str(error))
        holds = {"usage limit": reset}
    return await wait_until_ready(watcher, holds, deadline) if holds else {}


def known_reset(holds):
    resets = [reset for reset in holds.values() if reset is not None]
    return max(resets) if resets and len(resets) == len(holds) else None


def next_command(args, name, reset=None):
    parts = ["python3", str(Path(__file__).resolve()), name, args.provider]
    if args.poll_seconds is not None:
        parts += ["--poll-seconds", str(args.poll_seconds)]
    if args.max_minutes != DEFAULT_MAX_MINUTES:
        parts += ["--max-minutes", str(args.max_minutes)]
    if reset is not None:
        parts += ["--reset", str(math.ceil(reset))]
    return f"`{shlex.join(parts)}`"


def report(args, holds, watcher):
    if holds:
        reset = known_reset(holds)
        until = f"until {local_time(reset)}" if reset else "with an unknown reset time"
        state = "PAUSE" if args.command == "watch" else "WAITING"
        lines = [f"watch-usage: {state} {until} ({' and '.join(holds)})."]
    elif args.command == "watch":
        lines = ["watch-usage: REARM. No pause needed yet."]
    else:
        lines = ["watch-usage: READY."]
    if watcher.failures:
        lines.append(f"Usage could not be read: {watcher.error}")
    elif watcher.last:
        lines.append(f"Usage: {watcher.last}.")
    if holds and args.command == "watch":
        lines.append(f"Next: start {next_command(args, 'wait', reset)} in the background, "
                     "stop each running subagent with TaskStop, then end your turn.")
    elif args.command == "watch":
        lines.append(f"Next: start {next_command(args, 'watch')} in the background again.")
    elif holds:
        lines.append(f"Next: start {next_command(args, 'wait', reset)} in the background again, "
                     "then end your turn.")
    else:
        lines.append("Next: resume each paused subagent with SendMessage, "
                     f"start {next_command(args, 'watch')} in the background, then continue the task.")
    return "\n".join(lines)


async def guard(args, source):
    watcher = Watcher(source, args.poll_seconds)
    deadline = time.time() + args.max_minutes * 60
    if args.command == "watch":
        holds = await watch(watcher, deadline)
    else:
        holds = await wait(watcher, deadline, args.reset)
    return report(args, holds, watcher)


def main():
    parser = argparse.ArgumentParser(description="Check usage, or watch it from inside an agent session.")
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser("status", help="Read the account's current usage")
    watcher = commands.add_parser("watch", help="Exit when work should pause, or after --max-minutes")
    waiter = commands.add_parser("wait", help="Exit when work can continue, or after --max-minutes")
    for command in (status, watcher, waiter):
        command.add_argument("provider", choices=("claude", "codex"))
    for command in (watcher, waiter):
        command.add_argument("--poll-seconds", type=int,
                             help="Fixed polling interval, 30 to 300 seconds (default: based on usage)")
        command.add_argument("--max-minutes", type=int, default=DEFAULT_MAX_MINUTES,
                             help="Exit after this many minutes, 1 to 1440 (default: 110)")
    waiter.add_argument("--reset", type=int, metavar="EPOCH",
                        help="Known reset time to use if usage cannot be read")
    args = parser.parse_args()
    if args.command != "status":
        command = watcher if args.command == "watch" else waiter
        if args.poll_seconds is not None and not 30 <= args.poll_seconds <= 300:
            command.error("--poll-seconds must be between 30 and 300")
        if not 1 <= args.max_minutes <= 1440:
            command.error("--max-minutes must be between 1 and 1440")
    source = ClaudeUsage() if args.provider == "claude" else CodexUsage()
    try:
        if args.command == "status":
            print(asyncio.run(source.read()))
            return 0
        stay_awake()
        print(asyncio.run(guard(args, source)), flush=True)
        return 0
    except KeyboardInterrupt:
        log("Stopped.")
        return 130
    except (UsageError, OSError) as error:
        log(str(error))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
