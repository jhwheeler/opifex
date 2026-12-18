#!/usr/bin/env python3
"""Missed-restart guard for Claude Code hooks.

PreCompact(auto): when the session being compacted wrote a run's thoughts/<run>/state.md,
it is an orchestrator that passed a restart point. Append the miss to that state.md and
print instructions for the compaction summary, so the summary opens with the two restart
lines. Never blocks compaction; any error exits 0 silently.
"""
import json, os, re, sys, time

STATE = re.compile(r"(?:^|[\s\"'=(/])((?:[^\s\"'=()]*/)?thoughts/([^/\s\"']+)/state\.md)")
SHELL_WRITE = re.compile(r"(>>?|\btee\s+(-a\s+)?|\bsed\s+-i[^|;&]*\s)\s*\S*thoughts/[^/\s\"']+/state\.md")


def last_state_write(transcript):
    """(path as written, run) of the last tool call in the transcript that wrote a state.md."""
    found = None
    with open(transcript, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "/state.md" not in line:
                continue
            try:
                content = json.loads(line).get("message", {}).get("content")
            except ValueError:
                continue
            for block in content if isinstance(content, list) else []:
                if not isinstance(block, dict) or block.get("type") != "tool_use":
                    continue
                ti = block.get("input") or {}
                if block.get("name") in ("Edit", "Write", "MultiEdit"):
                    text = str(ti.get("file_path", ""))
                elif block.get("name") == "Bash" and SHELL_WRITE.search(str(ti.get("command", ""))):
                    text = SHELL_WRITE.search(str(ti.get("command", ""))).group(0)
                else:
                    continue
                m = STATE.search(text)
                if m:
                    found = (m.group(1), m.group(2))
    return found


def main():
    payload = json.load(sys.stdin)
    if payload.get("trigger") != "auto":
        return
    found = last_state_write(payload.get("transcript_path") or "")
    if not found:
        return
    written, run = found
    path = written if os.path.isabs(written) else os.path.join(payload.get("cwd") or os.getcwd(), written)
    now = time.strftime("%Y-%m-%d %H:%MZ", time.gmtime())
    if os.path.isfile(path):
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"\n- {now} **Restart missed:** this orchestrator session auto-compacted. "
                    f"Finish this file, then `/clear` and `/deliver-tickets resume thoughts/{run}`.\n")
    print(f"This session is the orchestrator of the delivery run thoughts/{run} and has passed a restart point "
          f"(recorded in {written} at {now}). Open the summary with: the run's next step is to finish "
          f"{written} and give the user the two restart lines, `/clear` then "
          f"`/deliver-tickets resume thoughts/{run}`, before any other work.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
