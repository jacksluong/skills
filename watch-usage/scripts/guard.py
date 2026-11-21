#!/usr/bin/env python3

import argparse
import asyncio
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid

from usage import ClaudeUsage, CodexUsage, Usage, UsageError, UsageUnavailable, local_time, parse_window


DEFAULT_POLL_SECONDS = 60
RESET_GRACE_SECONDS = 10
QUOTA_ERROR = re.compile(r"you(?:'ve| have) hit your usage limit|usage limit (?:has been )?reached", re.I)

TASK_INSTRUCTIONS = """This task may be interrupted and continued in the same session when usage resets.
Keep a durable checkpoint after meaningful steps. Follow the checkout instructions for progress notes.
Record pending work and any side effects that must be checked before repeating an operation.
Use session-local subagents and foreground shell commands. Give subagents the same checkpoint instructions
and collect their results before finishing. Keep work inside this session, including delegated work.
Report any step that requires user input or permissions you do not already have.
"""

CONTINUE_INSTRUCTIONS = """The usage guard interrupted this task. Continue from the saved checkpoint.
Inspect the current files and pending operations before repeating anything. Recover completed subagent
results and resume or reassign only their unfinished work. The original task follows for reference.
"""


def log(message):
    print(f"watch-usage: {message}", file=sys.stderr, flush=True)


def session_id(value):
    return str(uuid.UUID(value))


def claude_hold(event, now):
    info = event.get("rate_limit_info", {})
    kind = info.get("rateLimitType")
    if kind not in ("five_hour", "seven_day"):
        return None
    try:
        percent = 100 if info["status"] == "rejected" else 100 * float(info["utilization"])
        window = parse_window(percent, info["resetsAt"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    usage = Usage(window, None) if kind == "five_hour" else Usage(None, window)
    return usage.holds(now)


def owned_processes(leader, tracked):
    rows = subprocess.check_output(
        ["ps", "-axo", "pid=,ppid=,stat=,lstart="], text=True, timeout=5
    ).splitlines()
    processes = {}
    for row in rows:
        pid, parent, status, started = row.split(maxsplit=3)
        if not status.startswith("Z"):
            processes[int(pid)] = (int(parent), started)

    owned = {}
    for pid, (_, started) in processes.items():
        try:
            if tracked.get(pid) == started or os.getsid(pid) == leader:
                owned[pid] = started
        except ProcessLookupError:
            continue

    while True:
        children = {pid: started for pid, (parent, started) in processes.items()
                    if parent in owned and pid not in owned}
        if not children:
            return owned
        owned.update(children)


def send_signal(pid, sig):
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        pass


class Job:
    def __init__(self, args, previous_session, prompt):
        self.args = args
        self.session = previous_session
        self.prompt = prompt
        self.hold = None
        self.quota_error = False
        self.result_error = False
        self.pause = asyncio.Event()
        self.tracked = {}

    async def __aenter__(self):
        env = os.environ.copy()
        if self.args.provider == "claude":
            env.update(CLAUDE_CODE_DISABLE_BACKGROUND_TASKS="1", CLAUDE_CODE_DISABLE_AGENT_VIEW="1",
                       CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS="0")
            command = ["claude", "--print", "--verbose", "--output-format", "stream-json",
                       "--permission-prompts", "none", "--no-chrome"]
            command += ["--resume", self.session] if self.session else ["--session-id", str(uuid.uuid4())]
            if self.args.claude_mode:
                command += ["--permission-mode", self.args.claude_mode]
        else:
            command = ["codex", "exec"]
            if self.session:
                command.append("resume")
            command.append("--json")
        if self.args.model:
            command += ["--model", self.args.model]
        if self.args.provider == "codex":
            if self.session:
                command.append(self.session)
            command.append("-")

        self.process = await asyncio.create_subprocess_exec(
            *command, env=env, start_new_session=True,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=16 * 1024 * 1024,
        )
        self.finished = asyncio.create_task(self.read_output())
        try:
            self.process.stdin.write(self.prompt.encode())
        finally:
            self.process.stdin.close()
        return self

    async def __aexit__(self, *_):
        try:
            await self.stop()
        finally:
            if not self.finished.done():
                self.finished.cancel()
            await asyncio.gather(self.finished, return_exceptions=True)

    async def stop(self):
        leader = self.process.pid
        try:
            self.track()
            if self.process.returncode is None:
                send_signal(leader, signal.SIGINT)
                await asyncio.wait((self.finished,), timeout=3)
            self.track()
            for sig, grace in ((signal.SIGTERM, 0.5), (signal.SIGKILL, 3)):
                if not self.tracked:
                    break
                for pid in self.tracked:
                    send_signal(pid, sig)
                deadline = time.monotonic() + grace
                while self.tracked and time.monotonic() < deadline:
                    await asyncio.sleep(0.05)
                    self.track()
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            try:
                os.killpg(leader, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise UsageError("Could not verify cleanup of the managed job.") from error
        if self.tracked:
            raise UsageError("Some managed job processes did not exit after interruption.")
        try:
            await asyncio.wait_for(self.process.wait(), timeout=5)
        except asyncio.TimeoutError as error:
            raise UsageError("The managed job did not exit after interruption.") from error

    def track(self):
        self.tracked = owned_processes(self.process.pid, self.tracked)

    async def read_output(self):
        while line := await self.process.stdout.readline():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if self.args.provider == "claude":
                self.observe_claude(event)
            else:
                self.observe_codex(event)
        code = await self.process.wait()
        return code if code > 0 else int(code != 0 or self.result_error)

    def remember_session(self, value):
        if not self.session:
            self.session = session_id(value)
            log(f"{self.args.provider} session {self.session}")

    def observe_claude(self, event):
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            self.remember_session(event["session_id"])
        elif kind == "rate_limit_event":
            self.quota_error |= event.get("rate_limit_info", {}).get("status") == "rejected"
            if hold := claude_hold(event, time.time()):
                self.hold = hold
                self.pause.set()
        elif kind == "assistant" and not event.get("parent_tool_use_id"):
            for block in event["message"].get("content", []):
                if block.get("type") == "text":
                    print(block["text"], flush=True)
        elif kind == "result":
            self.result_error = bool(event.get("is_error"))
            if self.result_error:
                for error in event.get("errors") or [event.get("result")]:
                    if isinstance(error, str):
                        self.quota_error |= bool(QUOTA_ERROR.search(error))
                        log(error)

    def observe_codex(self, event):
        kind = event.get("type")
        if kind == "thread.started":
            self.remember_session(event["thread_id"])
        elif kind == "item.completed" and event["item"].get("type") == "agent_message":
            print(event["item"]["text"], flush=True)
        elif kind == "turn.failed":
            message = event["error"]["message"]
            self.quota_error = bool(QUOTA_ERROR.search(message))
            self.result_error = True
            log(message)


async def watch(job, source, interval):
    pause = asyncio.create_task(job.pause.wait())
    try:
        while not job.finished.done():
            await asyncio.wait((job.finished, pause), timeout=interval,
                               return_when=asyncio.FIRST_COMPLETED)
            if job.finished.done():
                break
            if job.hold:
                return job.hold
            job.track()
            try:
                usage = await source.read()
            except UsageUnavailable as error:
                if not job.finished.done():
                    return error
                break
            if not job.finished.done() and (holds := usage.holds(time.time())):
                return holds
        return None
    finally:
        pause.cancel()
        await asyncio.gather(pause, return_exceptions=True)


async def read_with_retry(source, interval, error=None):
    failures = 0
    while True:
        if error is not None:
            failures += 1
            delay = max(error.retry_after, min(900, interval * 2 ** min(failures - 1, 5)))
            log(f"{error} Work on hold. Next check at {local_time(time.time() + delay)}.")
            await asyncio.sleep(delay)
        try:
            return await source.read()
        except UsageUnavailable as unavailable:
            error = unavailable


async def wait_until_ready(source, interval, condition=None):
    error = condition if isinstance(condition, UsageUnavailable) else None
    holds = condition if isinstance(condition, dict) else {}
    while True:
        if holds:
            now = time.time()
            reset = max(holds.values())
            check_at = reset + RESET_GRACE_SECONDS if reset > now else now + interval
            log(f"Waiting for {' and '.join(holds)}. Next check at {local_time(check_at)}.")
            while (remaining := check_at - time.time()) > 0:
                await asyncio.sleep(min(remaining, DEFAULT_POLL_SECONDS))
        usage = await read_with_retry(source, interval, error)
        error = None
        holds = usage.holds(time.time(), waiting_for_weekly="weekly" in holds)
        if not holds:
            return usage


async def run(args, source):
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    for sig in (signal.SIGTERM, signal.SIGHUP):
        loop.add_signal_handler(sig, task.cancel)

    previous_session = args.resume
    interval = args.poll_seconds
    usage = await wait_until_ready(source, interval)
    prompt = TASK_INSTRUCTIONS + "\nTask:\n" + args.task
    log(str(usage))
    while True:
        async with Job(args, previous_session, prompt) as job:
            condition = await watch(job, source, interval)
            if condition is not None:
                log("Pausing the managed job.")

        if condition is None:
            result = job.finished.result()
            if not result or not job.quota_error:
                return result
            condition = job.hold or (await read_with_retry(source, interval)).holds(time.time())
            if not condition:
                log("The provider reported a quota error outside the configured windows.")
                return result or 1

        if not job.session:
            raise UsageError("The job stopped before it reported a saved session ID.")
        previous_session = job.session
        usage = await wait_until_ready(source, interval, condition)
        log(f"Resuming {previous_session}. {usage}.")
        prompt = CONTINUE_INSTRUCTIONS + "\n" + TASK_INSTRUCTIONS + "\nTask:\n" + args.task


def main():
    parser = argparse.ArgumentParser(description="Check or guard a local agent's subscription usage.")
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser("status", help="Read the account's current usage")
    runner = commands.add_parser("run", help="Start a usage-guarded job in the current directory")
    for command in (status, runner):
        command.add_argument("provider", choices=("claude", "codex"))
    runner.add_argument("--poll-seconds", type=int, default=DEFAULT_POLL_SECONDS,
                        help="Active polling interval, 30 to 300 seconds (default: 60)")
    runner.add_argument("--resume", type=session_id, metavar="SESSION_ID",
                        help="Continue a stopped CLI session in the same directory")
    runner.add_argument("--model", help="Pass a model to the CLI")
    runner.add_argument("--claude-mode", choices=("acceptEdits", "auto", "dontAsk", "manual", "plan"),
                        help="Set Claude Code's permission mode for this run")
    runner.add_argument("task", help="Prompt for the managed job")
    args = parser.parse_args()
    managed = args.command == "run"
    if managed and os.name != "posix":
        runner.error("guarded runs require a POSIX terminal")
    if managed and not 30 <= args.poll_seconds <= 300:
        runner.error("--poll-seconds must be between 30 and 300")
    if managed and args.provider == "codex" and args.claude_mode:
        runner.error("--claude-mode is only available for Claude Code")
    source = ClaudeUsage(managed) if args.provider == "claude" else CodexUsage()
    try:
        if managed:
            return asyncio.run(run(args, source))
        print(asyncio.run(source.read()))
        return 0
    except (KeyboardInterrupt, asyncio.CancelledError):
        log("Stopped.")
        return 130
    except (UsageError, OSError) as error:
        log(str(error))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
