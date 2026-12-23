---
name: watch-usage
description: Check Claude Code or Codex subscription usage, or guard a long task from inside the current Claude Code session so it pauses itself and its subagents near the usage limit and continues after each reset. Use when asked to monitor the five-hour window or to keep unattended work and its subagents going across resets. Invoke it before any other skill or tool in the same request.
---

# Watch Usage

Use [guard.py](./scripts/guard.py) to check account usage and to guard a task from inside the current session. Run the script with Python 3.10 or newer, using the absolute path to this skill's `scripts/guard.py`. The user runs nothing. Start, restart, and stop every guard command and scheduled job yourself.

## Check usage

Before any other skill or tool call in the turn, run `status` for each provider the user wants to guard. If it fails, stop and report the error. Do not start the task.

```bash
python3 /path/to/watch-usage/scripts/guard.py status claude
python3 /path/to/watch-usage/scripts/guard.py status codex
```

- Claude uses Claude Code's own sign-in from the macOS Keychain or `~/.claude/.credentials.json`. Sign Claude Code in with a Claude subscription. If that sign-in is missing or expired, the script uses the session saved by [ClaudeUsageBar](https://github.com/Artzainnn/ClaudeUsageBar) on macOS, which must use the same workspace. Keep tokens and cookies out of prompts, logs, and command arguments.
- Codex reads the `codex` bucket from its local app server. Use a CLI signed in with ChatGPT.

## Guard a task

The guard runs in Claude Code and uses its background Bash commands, TaskStop, SendMessage, and CronCreate. In Codex, only check usage.

1. After `status` succeeds, start the watcher with the Bash tool in the background, with the longest timeout the tool allows:

   ```bash
   python3 /path/to/watch-usage/scripts/guard.py watch claude
   ```

2. Do the task. Run every subagent in the background, and record each one's ID and task in the progress note. Tell each subagent to save progress after meaningful steps, run shell commands in the foreground, and start no subagents of its own.
3. Each `watch` and `wait` command ends with a `watch-usage:` line and a `Next:` line that gives the exact command to run next. When one finishes, read its output and follow the `Next:` line:
   - `PAUSE`: start the `wait` command, stop each running subagent with TaskStop, and record the paused subagents and your next step in the progress note. Then end your turn without starting other work.
   - `WAITING`: start the `wait` command again and end your turn.
   - `READY`: resume each paused subagent, and each one that failed on a usage limit, with SendMessage. Start `watch` again and continue the task.
   - `REARM`: start `watch` again.

   If a guard command ends without these lines, start it again.
4. Keep one fallback job. Whenever `status` or a guard line shows a 5-hour reset that has no fallback yet, delete the old fallback and schedule a one-shot CronCreate job two minutes after that reset, with the prompt `watch-usage fallback: check whether the guarded task stopped on a usage limit.` When it fires, run `status`. If the task stopped on a usage limit, follow `READY` if no pause applies, or start `wait` if one does. Otherwise end the turn.
5. When the task ends, stop the guard command with TaskStop and delete the fallback job.

Resume each subagent with this message: "The usage guard stopped you while usage reset. The user did not reject anything. The step you were on may have partly run, so check its state before repeating it. Then continue your task."

- Stopping a subagent interrupts its current step and kills the command it is running. If the user stopped a subagent, SendMessage cannot resume it. Tell the user.
- If the user writes during a pause, answer them and keep the work paused until `READY`, unless they say otherwise.
- `watch` and `wait` exit on their own after 110 minutes, because some hosts stop background commands after two hours.
- The guard keeps the Mac awake while a command runs. Keep the session open.

## Pause rules

- Pause at 95% of the five-hour window. Pause for the overall weekly window at 97% if its reset is less than six hours away. If both apply, wait for the later reset.
- `watch` checks every 10 minutes below 70% usage, every 5 minutes below 85%, and every 2 minutes from 85%. The weekly window counts only if its reset is less than six hours away. `--poll-seconds` sets a fixed interval of 30 to 300 seconds.
- `wait` rechecks usage after the reported reset before it reports `READY`. There is no limit on the number of windows.
- A failed usage read does not pause the work unless the last good reading was within 5 points of a pause threshold. While paused, `wait` reports `READY` once the known reset time passes, even if it cannot read usage.
