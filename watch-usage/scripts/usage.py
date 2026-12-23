import asyncio
import hashlib
import http.client
import json
import math
import os
import re
import subprocess
import sys
import time
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path


REQUEST_TIMEOUT = 15
WEEKLY_WAIT_SECONDS = 6 * 60 * 60
FIVE_HOUR_THRESHOLD = 95
WEEKLY_THRESHOLD = 97
ORG_ID = re.compile(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")


class UsageError(Exception):
    pass


class UsageUnavailable(UsageError):
    def __init__(self, message, retry_after=0):
        super().__init__(message)
        self.retry_after = retry_after


class TokenRejected(UsageError):
    pass


@dataclass(frozen=True)
class Window:
    percent: float
    reset: float | None


@dataclass(frozen=True)
class Usage:
    five_hour: Window | None
    weekly: Window | None

    def holds(self, now, waiting_for_weekly=False, margin=0):
        holds = {}
        if self.five_hour and self.five_hour.percent >= FIVE_HOUR_THRESHOLD - margin:
            holds["5-hour"] = self.five_hour.reset
        if (
            self.weekly
            and self.weekly.percent >= WEEKLY_THRESHOLD - margin
            and self.weekly.reset is not None
            and (
                0 < self.weekly.reset - now < WEEKLY_WAIT_SECONDS
                or (waiting_for_weekly and self.weekly.reset <= now)
            )
        ):
            holds["weekly"] = self.weekly.reset
        return holds

    def highest_percent(self, now):
        percents = [self.five_hour.percent] if self.five_hour else []
        if self.weekly and self.weekly.reset is not None and self.weekly.reset - now < WEEKLY_WAIT_SECONDS:
            percents.append(self.weekly.percent)
        return max(percents, default=0)

    def __str__(self):
        parts = []
        for name, window in (("5-hour", self.five_hour), ("weekly", self.weekly)):
            if window is None:
                parts.append(f"{name} unavailable")
            else:
                reset = f" (resets {local_time(window.reset)})" if window.reset else ""
                parts.append(f"{name} {window.percent:g}%{reset}")
        return ", ".join(parts)


def local_time(timestamp):
    return datetime.fromtimestamp(timestamp).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


def parse_window(percent, reset):
    if type(percent) not in (int, float) or not 0 <= percent < math.inf:
        raise ValueError("invalid utilization")
    if isinstance(reset, str):
        date = datetime.fromisoformat(reset.replace("Z", "+00:00"))
        if date.tzinfo is None:
            raise ValueError("reset has no time zone")
        reset = date.timestamp()
    if reset is None:
        return Window(percent, None)
    if type(reset) not in (int, float) or not 0 < reset < 253402300799:
        raise ValueError("invalid reset")
    return Window(percent, reset)


def retry_seconds(value):
    if value:
        try:
            return max(0, int(value))
        except ValueError:
            try:
                return max(0, parsedate_to_datetime(value).timestamp() - time.time())
            except (ValueError, OverflowError, OSError):
                pass
    return 0


def https_json(host, path, headers, name, rejected):
    try:
        with closing(http.client.HTTPSConnection(host, timeout=REQUEST_TIMEOUT)) as connection:
            connection.request("GET", path, headers=headers)
            response = connection.getresponse()
            if response.status in (408, 429) or response.status >= 500:
                raise UsageUnavailable(f"{name} usage returned HTTP {response.status}.",
                                       retry_seconds(response.getheader("Retry-After")))
            if response.status in (401, 403):
                raise rejected(f"{name} usage returned HTTP {response.status}.")
            if response.status != 200:
                raise UsageError(f"{name} usage returned HTTP {response.status}.")
            data = json.loads(response.read(1024 * 1024))
    except (OSError, http.client.HTTPException) as error:
        raise UsageUnavailable(f"{name} usage request failed.") from error
    except (ValueError, UnicodeError) as error:
        raise UsageError(f"{name} returned an invalid usage response.") from error
    if not isinstance(data, dict):
        raise UsageError(f"{name} returned an invalid usage response.")
    return data


def claude_token():
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    raw = None
    if sys.platform == "darwin":
        service = "Claude Code-credentials"
        if config:
            service += "-" + hashlib.sha256(unicodedata.normalize("NFC", config).encode()).hexdigest()[:8]
        try:
            raw = subprocess.check_output(
                ["/usr/bin/security", "find-generic-password", "-s", service, "-w"],
                text=True, stderr=subprocess.DEVNULL, timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    if raw is None:
        try:
            raw = (Path(config or Path.home() / ".claude") / ".credentials.json").read_text()
        except OSError as error:
            raise TokenRejected("Claude Code has no saved sign-in.") from error
    try:
        oauth = json.loads(raw)["claudeAiOauth"]
        token = oauth["accessToken"]
        expires = oauth.get("expiresAt")
    except (ValueError, KeyError, TypeError) as error:
        raise TokenRejected("Claude Code is not signed in with a Claude subscription.") from error
    if not isinstance(token, str) or not token:
        raise TokenRejected("Claude Code is not signed in with a Claude subscription.")
    if type(expires) in (int, float) and expires / 1000 <= time.time():
        raise TokenRejected("Claude Code's sign-in has expired.")
    return token


class ClaudeUsage:
    def __init__(self):
        self.organization = None

    async def read(self):
        return await asyncio.to_thread(self._read)

    def _read(self):
        try:
            data = https_json("api.anthropic.com", "/api/oauth/usage", {
                "Authorization": f"Bearer {claude_token()}",
                "anthropic-beta": "oauth-2025-04-20",
                "Accept": "application/json",
                "User-Agent": "watch-usage",
            }, "Claude", TokenRejected)
        except TokenRejected as error:
            cookie = self._usagebar_cookie()
            if cookie is None:
                raise TokenRejected(f"{error} Run Claude Code to refresh its sign-in.") from error
            try:
                data = self._usagebar_usage(cookie)
            except UsageUnavailable:
                raise
            except UsageError as fallback:
                raise UsageError(f"{error} {fallback}") from fallback
        return claude_snapshot(data)

    @staticmethod
    def _usagebar_cookie():
        if sys.platform != "darwin":
            return None
        try:
            cookie = subprocess.check_output(
                ["/usr/bin/defaults", "read", "com.claude.usagebar", "claude_session_cookie"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=5,
            ).strip()
        except (OSError, subprocess.SubprocessError):
            return None
        if not cookie or "\n" in cookie or "\r" in cookie:
            return None
        return cookie

    def _usagebar_usage(self, cookie):
        cookies = dict(part.strip().split("=", 1) for part in cookie.split(";") if "=" in part)
        org = cookies.get("lastActiveOrg")
        if org is None:
            bootstrap = self._usagebar_get("/api/bootstrap", cookie)
            account = bootstrap.get("account")
            if isinstance(account, dict):
                org = account.get("lastActiveOrgId")
        if not isinstance(org, str) or not ORG_ID.fullmatch(org):
            raise UsageError("ClaudeUsageBar’s active workspace could not be determined.")
        if self.organization is None:
            self.organization = self._cli_organization()
        if self.organization != org.lower():
            raise UsageError("Claude Code and ClaudeUsageBar must use the same Claude workspace.")
        return self._usagebar_get(f"/api/organizations/{org}/usage", cookie)

    @staticmethod
    def _cli_organization():
        try:
            data = json.loads(subprocess.check_output(
                ["claude", "auth", "status"], text=True, stderr=subprocess.DEVNULL, timeout=10
            ))
            if data.get("loggedIn") and data.get("authMethod") == "claude.ai":
                return data["orgId"].lower()
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, AttributeError):
            pass
        raise UsageError("Sign Claude Code in with the Claude subscription used by ClaudeUsageBar.")

    @staticmethod
    def _usagebar_get(path, cookie):
        return https_json("claude.ai", path, {
            "Cookie": cookie,
            "Accept": "application/json",
            "Origin": "https://claude.ai",
            "Referer": "https://claude.ai",
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        }, "ClaudeUsageBar", UsageError)


def claude_snapshot(data):
    try:
        def window(key):
            entry = data[key]
            if entry is None or entry.get("utilization") is None:
                return None
            return parse_window(entry["utilization"], entry.get("resets_at"))

        return Usage(window("five_hour"), window("seven_day"))
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as error:
        raise UsageError("Claude returned an unrecognized usage snapshot.") from error


class CodexUsage:
    async def read(self):
        try:
            server = await asyncio.create_subprocess_exec(
                "codex", "app-server", "--listen", "stdio://",
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except FileNotFoundError as error:
            raise UsageError("Install the Codex CLI and sign in with ChatGPT first.") from error
        try:
            data = await asyncio.wait_for(self._request(server), REQUEST_TIMEOUT)
        except (OSError, asyncio.TimeoutError) as error:
            raise UsageUnavailable("Codex usage request failed or timed out.") from error
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise UsageError("The Codex app server returned an invalid usage response.") from error
        finally:
            if server.returncode is None:
                try:
                    server.terminate()
                except ProcessLookupError:
                    pass
            try:
                await asyncio.wait_for(server.communicate(), 3)
            except asyncio.TimeoutError:
                if server.returncode is None:
                    server.kill()
                await server.communicate()

        try:
            bucket = (data.get("rateLimitsByLimitId") or {}).get("codex") or data["rateLimits"]
            if bucket.get("limitId") not in (None, "codex"):
                raise ValueError("unexpected bucket")
            windows = {
                window["windowDurationMins"]: parse_window(window["usedPercent"], window["resetsAt"])
                for window in (bucket["primary"], bucket["secondary"]) if window is not None
            }
            if not windows.keys() & {300, 10080}:
                raise ValueError("missing subscription windows")
            return Usage(windows.get(300), windows.get(10080))
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as error:
            raise UsageError("Codex returned an unrecognized subscription usage snapshot.") from error

    @staticmethod
    async def _request(server):
        async def send(message):
            server.stdin.write(json.dumps(message).encode() + b"\n")
            await server.stdin.drain()

        async def request(number, method, params=None):
            message = {"id": number, "method": method}
            if params is not None:
                message["params"] = params
            await send(message)
            while line := await server.stdout.readline():
                reply = json.loads(line)
                if reply.get("id") == number:
                    if "error" in reply:
                        code = reply["error"].get("code")
                        if code in (-32600, -32601, -32602):
                            raise UsageError(f"The Codex app server rejected {method} ({code}).")
                        raise UsageUnavailable(f"The Codex app server could not complete {method}.")
                    return reply["result"]
            raise UsageError("The Codex app server exited before reporting usage.")

        await request(1, "initialize", {"clientInfo": {"name": "watch-usage", "version": "1.0.0"}})
        await send({"method": "initialized"})
        auth = await request(2, "account/read", {"refreshToken": False})
        if not auth.get("requiresOpenaiAuth") or (auth.get("account") or {}).get("type") != "chatgpt":
            raise UsageError("Sign Codex in with ChatGPT to read subscription usage.")
        return await request(3, "account/rateLimits/read")
