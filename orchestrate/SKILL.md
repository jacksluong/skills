---
name: orchestrate
description: Plan a complex task, then hand it to subagents in a git worktree the user is not working in. An implementer carries out the plan, a reviewer checks the result, and a fixer addresses the review. In a shared repo, the work goes out as draft PRs, stacked when they build on each other. Use only when the user asks for this skill by name, or asks to have subagents implement, review, and fix a task. Not for tasks small enough to do directly, for reviewing PRs, or for only writing a plan.
argument-hint: "[plan file or task]"
---

# Orchestrate

You are the planner and orchestrator. Settle the plan, then have three subagents in turn implement it, review the result, and address the review. The subagents read, write, and test the code, which keeps your context free for the whole session, so do not edit code yourself. Your part is the judgment: write a plan they can follow, and check what they hand back against what the plan is for. In a shared repo, open the work as draft PRs at the end. Otherwise nothing gets pushed.

## Subagents

| Subagent | Model | Effort | Instructions |
| --- | --- | --- | --- |
| Implementer | Opus | high, or xhigh for hard work (Step 3) | [implementer.md](./implementer.md) |
| Reviewer | Opus | xhigh | [reviewer.md](./reviewer.md) |
| Fixer | Opus | same as the implementer | [fixer.md](./fixer.md) |

- Start each subagent fresh, never as a fork of your conversation. It works only from what you give it.
- Set the model and effort explicitly on every start if the harness lets you, and use a general-purpose agent type, not a lightweight search agent. Use the latest version of each model in the table. In Claude Code, pass the model's alias, such as `opus`. If the harness cannot run the model, use its most capable model at the same effort, and say so in the summary.
- Tell each subagent to read and follow its instructions file, given by its absolute path in this skill's folder. Do not paraphrase the file.
- Subagents hand off through files in the run folder. Each one writes its report to the path you give it, and the next one reads it from there. Do not retype a report into a prompt.
- Each report starts with the model that ran, since a harness setting can override the model you set. If it names a different model, say so in the summary.
- Run them one at a time, in the background if the harness can. Do not change the worktree while one runs. Git commands that only read, such as `git diff` and `git log`, are fine.
- If the harness has no subagents, do each step yourself with the same instructions, and say in the summary that the review was not independent.

## Before you start

Invoke the `watch-usage` skill before any other tool call, and guard this whole task with it for the provider you are running on. Follow its instructions as written. If the skill is not installed, go on without the guard, and say so in the summary.

Then create the run folder with `mktemp -d`. It holds the subagents' reports and your progress note.

The guard asks for a progress note that lists each running subagent. Keep it as `progress.md` in the run folder, not in the worktree, where a subagent's own note could overwrite it. The three instructions files already cover what the guard asks of subagents. Tell any other subagent you start, such as a search agent, what the guard asks.

## Step 1: Settle the plan

Find the plan, in this order:

1. A plan file named in the arguments, or one written earlier in the session, such as `.plans/<topic>.md`.
2. A plan agreed on earlier in the session, in chat or in plan mode.
3. The task described in the arguments or in the session so far. Draft a plan from it.

Before you draft a plan or fill gaps in one, read the repo's instruction files (CLAUDE.md, AGENTS.md, and CONTRIBUTING.md, whichever exist) and the code the task touches. When finding that code takes a wide search, send a search agent and read what it points to. Look up facts that change over time, such as library versions and API behavior, instead of relying on memory.

**PRs.** The work goes out as PRs when the repo is on GitHub and other people work in it, or its changes go through PRs. Signs include other authors in `git log`, merged PRs in `gh pr list --state merged`, and repo instructions that describe opening PRs. Otherwise, skip every PR part of this skill, and the work stays as commits in the worktree.

For PRs, add a breakdown to the plan. Split the work so that each PR holds one logical change a reviewer can follow, and no PR is too big to review well. Keep a change that is easy to review as a whole in one PR. For each PR, give its branch name, following the convention in `git branch -a`, the plan steps it covers, and its base:

- **Stacked:** when a PR builds on the one before it, base it on that PR's branch, and put the changes others depend on in the lower PRs. Step 7 links the chain as a GitHub [stacked PR](https://docs.github.com/en/pull-requests/how-tos/stacked-pull-requests).
- **Independent:** when PRs are separate lines of work, base each on the branch the work starts from. Independent PRs must not change the same lines, so they merge in any order without conflicts. If two need the same lines, move that change into one of them, or stack them.

Each PR must build and pass the repo's checks with only the PRs below it.

The plan is ready when someone who missed the session could carry it out without asking questions. The subagents follow its words closely and know nothing else about the session, so it states:

- The goal, in the user's own words where they gave them, why the user wants it, and the scope, including what is out of scope.
- The approach, and every decision already made, each with its reason, including the user's decisions from the session. A reason lets the implementer handle a case the plan did not foresee.
- Steps that name the files, modules, or commands they touch.
- What you learned from the code that a newcomer would miss: callers and data that depend on the current behavior, constraints, and traps.
- The check commands: the exact commands for the repo's checks, such as tests, lint, type checks, and build, which you find in its docs, package scripts or Makefile, and CI config.
- Acceptance criteria, numbered A1, A2, and so on. They turn the intent into things the implementer and the reviewer can confirm one by one, so write each as something a person can observe or find in the code. Cover:
  - What the user must be able to do or see when the work is done. Include at least one criterion that exercises the real thing from end to end when that can run locally, such as running the command or calling the endpoint. For one that needs a running server, give one command that starts it, waits for it, runs the check, and stops it.
  - The behavior that must stay as it is.
  - Each place where a step could be done to the letter and still miss its point, with the point.
- The PR breakdown, if the work goes out as PRs.

Then read the plan once as the implementer would, with only the plan and the repo. Rewrite any step that can be read two ways.

If the plan leaves open a decision only the user can make, such as a product choice or a tradeoff they have not weighed in on, ask before going on. Settle the rest yourself. Otherwise, do not wait for approval of the plan.

If the plan is not in a file, or its file lacks anything this step asks for, such as decisions from the session or the PR breakdown, write the full plan to `plan.md` in the run folder. Leave the user's plan file as it is. Pass the plan to every subagent by its absolute path, so all three read the same text. If the task covers only part of the plan, such as one milestone, name that part for every subagent.

## Step 2: Pick the checkout

If the user said where to work, work there. Otherwise, use the current checkout only when both of these hold:

- It is a linked worktree: `git rev-parse --git-dir` differs from `git rev-parse --git-common-dir`.
- Every commit on its branch that the default branch lacks, and every uncommitted change, came from you in this session. A new branch with neither also counts.

When you use the current checkout and the plan has a PR breakdown, its branch is the first PR's branch. Update the breakdown to match.

In every other case, create a new worktree. This covers the main checkout, and any branch that another session or the user worked on.

1. Use the first PR's branch from the breakdown, or pick a branch name that follows the convention in `git branch -a`.
2. Run `git fetch origin`. Start from the default branch as fetched, `origin/<default branch>`, or from another branch if the plan builds on its work, such as the current branch. If the plan needs uncommitted changes from another checkout, ask the user first.
3. Put the worktree where the repo's instructions say worktrees go. If they say nothing, use `.worktrees/<branch>` at the main checkout's root, the parent of `git rev-parse --path-format=absolute --git-common-dir`. If the path already exists, ask the user what to do with it.

   ```bash
   git worktree add -b <branch> <path> <start point>
   ```

4. Install dependencies the way the repo's docs describe, and copy the ignored files the code needs, such as `.env`, from the main checkout.

Switch the session into the worktree if your harness can. Otherwise run every later command from it.

Record the base commit: `git rev-parse HEAD` in a new worktree. If you made changes for this task earlier in the session, use the commit before them instead, and tell the implementer what they cover. The review covers everything after the base. Each independent PR and the bottom PR of each stack start from it.

If the work is not in a git repo, say so and ask the user how to go on.

## Step 3: Implement

Pick the effort for the implementer and the fixer:

- **high** by default.
- **xhigh** when the work is hard: data migrations, concurrency, security-sensitive changes, changes that cut across many modules, or a bug whose cause is not yet known.

Do not go above xhigh. It makes the run much longer for little gain.

Give the implementer:

- The worktree path, branch, and base commit.
- The plan's absolute path, and the part to do if not all of it.
- The paths to the repo's instruction files.
- The path for its report: `implementation.md` in the run folder.

When it reports:

- If it stopped, or left steps undone, settle the cause. Update the plan yourself when the fix is clear and stays within the plan's goal. Ask the user when it needs their decision. Make the update in `plan.md` in the run folder, copying the user's plan file there first if you passed that, and pass `plan.md` from then on. Then have it go on: send the answer to the same implementer if your harness can resume it, or start a new one with the updated plan and a note on what is already committed.
- Check that `git status --porcelain` prints nothing and that `git log <base>..<branch>` shows a commit for every step in scope, on the right branch. If changes are left uncommitted, have the implementer commit them.
- Read its Deviations and Choices. If one goes against the plan's goal or a decision the plan records, have the implementer redo that part now, before the review, resumed or started new in the same way.

## Step 4: Review

Start the reviewer. Give it:

- The worktree path and base commit.
- The plan's absolute path, and the part in scope.
- The paths to the repo's instruction files.
- The path for its report: `review.md` in the run folder.
- Where to look hardest, as a short list: the acceptance criteria you judge most likely to be missed, what the user stressed in the session, and the plan steps and files where the implementer reported a deviation or made a choice.

Write that list as places and questions, before you read the change yourself. Do not give the reviewer the implementer's report or reasons, or your own view of the change. It forms its own view from the plan and the code.

While the reviewer runs, or after it if your harness cannot run it in the background, check the change against the plan yourself. The reviewer hunts for bugs. You know what the user meant, which neither the reviewer nor the tests can see. Read `git diff --stat <base> <branch>`, then the diff of each PR against its base: `git diff <PR base>...<branch>`. For a diff too large to read in full, read the parts that carry the plan's decisions and its hardest steps. Read through git only, such as `git show <branch>:<path>`, since the reviewer may switch branches or change files in the worktree while it works. Look for:

- A step done to the letter that misses what it was for.
- Behavior the plan or the user wanted kept that the change dropped, such as a fallback.
- Work the plan did not ask for.
- A Deviation or Choice in the implementer's report whose reason does not hold up in the code.
- Tests that check what the code does instead of what the plan asked for.

When the reviewer reports, check that `git status --porcelain` prints nothing and that the worktree is on the branch it started on. If not, have the reviewer restore it. Then read `review.md` and edit it in place:

- Drop a required change if it does not say how the problem happens.
- Move it to the questions if it does not say how it was reproduced. Failures of the repo's checks that the change caused, conflicts between PRs, tests that cannot fail, and needless complexity are exempt.
- Compare its Acceptance lines with your own reading. Where the two differ on a criterion, look again, and add a finding if yours stands.
- Add what you found under an `Orchestrator:` heading, numbered O1, O2, and so on. For each, give the file and lines, what the plan meant, and what the code does instead.

If no required changes, questions, minor points, or findings of yours remain, skip Step 5.

## Step 5: Address the review

Record the head of each branch: `git rev-parse <branch>`. Then start the fixer. Give it:

- The worktree path, branch, and base commit.
- The plan's absolute path, and the part in scope.
- The paths to the repo's instruction files.
- The path to the implementer's report. Its Deviations and Choices hold reasons the reviewer did not see.
- The path to the review.
- The path for its report: `fixes.md` in the run folder.

When it reports:

- Check that `git status --porcelain` prints nothing and that each Fix and Fix differently item names its commit.
- Read what it changed: `git diff <head before the fixer> <branch>` for each branch. Check that each fix does what its item needed and nothing more.
- Check that each pushback gives a reason from the code, not a restatement of the implementer's choice.

If a fix is wrong or missing, or a pushback does not hold, send it back once with what you found. Whatever is still open after that goes in the summary.

Whenever this step or a later one sends work to a fixer, resume this fixer if your harness can. Otherwise start a new one with the inputs above, except that the review is a new file in the run folder that holds only the new items, and its report goes to a new file. Start one the same way if this step was skipped.

## Step 6: Run the final checks

Once the last subagent has finished, run the plan's check commands yourself, on each branch. Also run the plan's end-to-end acceptance criteria that can run locally. The reports say what passed, and this run shows it.

Send the output to a file in the run folder and read only its end, so a long log stays out of your context:

```bash
<command> > <run folder>/checks.log 2>&1; echo "exit $?"; tail -n 30 <run folder>/checks.log
```

If a check fails because of the change, have a fixer fix it (Step 5), with the failing command and the end of its output as the item. Then run the checks again. If a check still fails after two rounds, go on, and put the failure first in the summary. A failure the reports already trace to something other than the change goes in the summary as it is. End on the branch the worktree started on.

## Step 7: Open the PRs

Skip this step if the work does not go out as PRs.

1. Check that independent PRs still merge without conflicts. For each pair of branches that are not in the same stack, using the top branch of a stack, `git merge-tree --write-tree --quiet <a> <b>` must exit 0. If a pair conflicts, change the breakdown, such as moving the shared change into one PR or stacking the two, and have a fixer apply it (Step 5). Then check again, and rerun Step 6 on the branches that changed.
2. Push every branch: `git push -u origin <branch>`.
3. Create each PR as a draft, lower PRs in a stack first. Its base is the branch the work started from, or for a stacked PR, the branch of the PR below it.

   ```bash
   gh pr create --draft --base <base> --head <branch> --title "<title>" --body-file <file>
   ```

   Follow the repo's PR template, if it has one, and the title style of its recent PRs. The body says what the PR changes and why, and how it was verified. For a stacked PR, it also names the PR it builds on. Do not mention AI.
4. Link each stack on GitHub, with its PR numbers from bottom to top: `gh stack link <bottom> ... <top>`. Do not pass `--open`, since it marks the PRs ready for review. If the `gh stack` extension is missing, or the repo does not have stacked PRs enabled, leave the PRs chained by their base branches. Say so in the summary, with the `gh stack link` command to run later.
5. Confirm that each PR is still a draft: `gh pr view <n> --json isDraft`.

Never mark a PR ready for review.

## Step 8: Summary

End the usage guard the way `watch-usage` describes. Then end with:

- The worktree's path, and each branch with its commits since its base (`git log --oneline <base>..<branch>`).
- The PRs, if any: link, title, base, and whether each stack is linked on GitHub.
- The effort you picked in Step 3, with a one-line reason, and any subagent that ran on a different model than you set.
- What was built, measured against the plan: deviations, choices the plan left open, and anything not done.
- One bullet per review item, yours included: what was found, how the fixer handled it, and the commit or the reason. Leave out No action items.
- The results of your own run of the checks in Step 6.
- Problems the subagents noticed but left alone.
- A question for each Needs input item. When the user answers, start the usage guard again and have a fixer apply the answers (Step 5). If the PRs are already open, push the updated branches. Push branches that a rebase rewrote with `--force-with-lease`, and only those.
