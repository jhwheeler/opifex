---
name: deliver-tickets
description: Run or resume an Opifex ticket delivery workflow in Codex using the same project profile and run state as Claude.
---

# Deliver tickets in Codex

Resolve this skill's real path; the Opifex root is two directories above it. Read its `commands/deliver-tickets.md` and the current repo's `.claude/opifex.md` before starting. The command defines modes, gates, artifacts, PR review, QA and hand-off. The profile supplies project facts. Follow the repo's `AGENTS.md` and its memory and domain guide pointers. If the profile is missing, stop as the command requires.

For `resume thoughts/<run>`, read that run's `state.md` first and only the artifacts it names for the next step. Reconcile recorded branch and PR heads with current facts before taking ownership. The file is the hand-off contract. If Claude is actively orchestrating the same run, leave it with Claude; do not run two orchestrators against one state file.

## Codex execution

- Preserve the run's ticket modes, hard decision gates, stop calls, lane dependencies, QA obligations, and naming convention. An answer to one gate does not authorize crossing a later gate. Record decisions and their sources in `state.md`.
- Use Codex tools for phases that Claude assigns to `pipeline-agent` or `pipeline-builder`. Spawn separate producer and checker agents when the current instructions authorize delegation. A checker must not review work it authored. Never ask a child agent to spawn another child. Run child agents sequentially.
- Before **every** Codex child spawn, run `python3 <resolved skill directory>/scripts/check-capacity.py`. A denial permits only mechanical orchestration in the root session; wait for capacity before judgment or code work. Do not bypass it. This reads Claude's Opifex cap and available memory. A missing or unreadable budget file denies the spawn; configure Codex to read the same `AGENT_BUDGET_STATE` or `OPIFEX_STATE_DIR` that Claude's hook uses. It is an admission check, not an atomic shared reservation; another session can start between the check and spawn. Recheck if the spawn is delayed. Keep at most one Codex child live even when the script allows more.
- Claude's Agent hook, subagent types, resume ids, and usage ledger do not cover Codex agents. Record Codex agent names, task, return, and next step in `state.md`; label Codex cost as unavailable rather than attributing it to Claude's report. A Codex child is not resumable by Claude. At hand-off, finish or stop Codex children and give Claude paths to their artifacts.
- Use the profile's tracker, QA host, worktree, validation and PR instructions. Do not treat credentials being readable as permission to use them. Honor the current repo's production access and PR authorization rules.
- Keep `state.md` current before a pause, compaction, gate or agent hand-off. Include current owner (`Codex` or `Claude`), timestamp in UTC from a clock, live child count, lane and PR heads, decisions, artifact paths, blocked items and the exact next action. For a Claude hand-off, give `/deliver-tickets resume thoughts/<run>` and the path. For a Codex hand-off, give `$deliver-tickets resume thoughts/<run>`.

## Compatibility limits

Codex cannot invoke Claude's `PreToolUse(Agent)` hook or inherit a live Claude subagent. The capacity script reads its state, but it does not reserve a Claude slot or count other Codex sessions. Keep concurrent Codex work conservative. If an Opifex step depends on Claude-only usage accounting or a live-agent resume, state the gap in `state.md` and use the run artifacts to restart the phase with a fresh agent when safe.
