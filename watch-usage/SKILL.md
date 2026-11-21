---
name: watch-usage
description: Check Claude Code or Codex subscription usage, or run a long local agent task that pauses near the usage limit and continues automatically after each reset. Use when asked to monitor the five-hour window or to guard unattended work and its subagents across resets.
---

# Watch Usage

Use [guard.py](./scripts/guard.py) to check account usage or run a task under a local supervisor. Run the script with Python 3.10 or newer. Use the absolute path to this skill's `scripts/guard.py` if the job runs from another directory.

## Check usage

```bash
python3 /path/to/watch-usage/scripts/guard.py status claude
python3 /path/to/watch-usage/scripts/guard.py status codex
```

- Claude uses the session saved by ClaudeUsageBar on macOS. Configure Claude Code and ClaudeUsageBar for the same account and workspace before running a task. If the usage read fails with an authentication error, update the session in ClaudeUsageBar. Keep the cookie out of prompts, logs, and command arguments. [ClaudeUsageBar](https://github.com/Artzainnn/ClaudeUsageBar)
- Codex reads the `codex` bucket from its local app server. Use a CLI signed in with ChatGPT.

## Guard a task

Start the supervisor in a persistent POSIX terminal from the task's intended checkout. Use the provider the user asked to guard. Keep the supervisor running independently of the agent session and keep the machine awake. If the current harness cannot keep that process alive through a reset, give the user the launch command for their local terminal before doing the long task.

```bash
python3 /path/to/watch-usage/scripts/guard.py run claude 'Finish the task in .progress.md'
python3 /path/to/watch-usage/scripts/guard.py run codex 'Finish the task in .progress.md'
```

To move existing work under the guard, checkpoint the task and its subagents, stop the original CLI session, then start the supervisor in the same checkout with `run <provider> --resume <session-id> 'Continue the task'`. Claude Code provides the current ID as `${CLAUDE_SESSION_ID}`. In Codex CLI, look up the session in `/status`. The supervisor prints the session ID for new jobs. It controls the local processes it starts. Desktop, cloud, and independently started sessions run outside its control.

The supervisor runs the CLI noninteractively with its existing tool permissions. Claude also supports `--claude-mode` if the user picks a mode for the run. Use foreground subagents in Claude Code. Permission requests or missing user input can leave work pending. The main agent and its subagents should save progress and keep shell commands in the foreground. The guard stops the managed job, then continues the saved session. The main agent resumes or reassigns unfinished subagent work from the checkpoint. Check the current state before retrying interrupted operations.

## Pause rules

- Pause at 95% of the five-hour window. Pause for the overall weekly window at 97% if its reset is less than six hours away. If both apply, wait for the later reset. A hard quota error outside these windows ends the run and reports the error.
- Check every 60 seconds while running by default. `--poll-seconds` accepts 30 to 300 seconds. ClaudeUsageBar polls every 300 seconds. Claude Code's usage events can also trigger a pause between polls.
- Recheck usage after the reported reset before continuing. Retry transient usage read failures with backoff while the task is paused. The loop has no limit on the number of windows. Press Ctrl+C in the supervisor terminal to end the run.
