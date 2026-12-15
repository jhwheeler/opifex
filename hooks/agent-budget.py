#!/usr/bin/env python3
"""Agent spend guard for Claude Code hooks.

PreToolUse(Agent): deny when live agents >= CAP, when spawns in the last hour >= HOURLY,
or when the prompt invokes /code-review without a ROUND=1 tag. The literal token
DEV_USAGE_CAP_OVERRIDE anywhere in the prompt bypasses every check. SubagentStart/SubagentStop keep
the live list honest; entries older than STALE_SEC, and agents whose transcript ends in an API error, are dropped
so a killed agent does not hold a slot forever. Usage: agent-budget.py pre|start|stop|reset|status
State: $AGENT_BUDGET_STATE, else agent-budget.json in $OPIFEX_STATE_DIR (default ~/.opifex)
(the pre-Opifex path), else in ~/.opifex.
"""
import fcntl, json, os, re, sys, time

STATE = os.environ.get("AGENT_BUDGET_STATE") or os.path.join(
    os.environ.get("OPIFEX_STATE_DIR") or os.path.expanduser("~/.opifex"),
    "agent-budget.json")
CAP = int(os.environ.get("AGENT_CAP", "2"))
HOURLY = int(os.environ.get("AGENT_HOURLY_CAP", "8"))
STALE_SEC = 6 * 3600  # a design or build phase can run for hours; `reset` clears a truly dead slot
PENDING_SEC = 300
ERROR_GRACE_SEC = 60
OVERRIDE = "DEV_USAGE_CAP_OVERRIDE"
ROUND1 = re.compile(r"ROUND\s*=\s*1\b")
ROUND_N = re.compile(r"ROUND\s*=\s*(\d+)\b")
MAX_ROUNDS = int(os.environ.get("AGENT_MAX_ROUNDS", "3"))
CODE_REVIEW = re.compile(r"(?<!not )(?<!never )(?<!no )(?<!n't )(?<!re-)\b(invoke|run|use|call)\b[^\n]{0,40}(/code-review|skill\W{0,3}code-review|code-review skill)", re.IGNORECASE)
FINDER = re.compile(r"^(standards|correctness|adversarial|reconcile) review", re.IGNORECASE)


def load():
    if not os.path.exists(STATE):
        return {"live": [], "spawns": []}
    try:
        with open(STATE) as f:
            return json.load(f)
    except Exception:
        return {"live": [], "spawns": []}


def save(state):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, STATE)


def died_on_api_error(entry, now):
    # An agent killed by an API error (a usage limit, say) never fires SubagentStop.
    tp = entry.get("tp")
    if not tp:
        return False
    try:
        if now - os.path.getmtime(tp) < ERROR_GRACE_SEC:
            return False
        with open(tp, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 65536))
            last = f.read().strip().splitlines()[-1]
        return bool(json.loads(last).get("isApiErrorMessage"))
    except Exception:
        return False


def prune(state, now):
    # A spawn whose SubagentStart never bound it (the spawn failed after PreToolUse) frees after PENDING_SEC.
    state["live"] = [e for e in state["live"]
                     if now - e["t"] < (STALE_SEC if e.get("aid") or "pending" not in e else PENDING_SEC)
                     and not died_on_api_error(e, now)]
    state["spawns"] = [t for t in state["spawns"] if now - t < 3600]


def deny(reason):
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }))
    sys.exit(0)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "pre"
    payload = {}
    if mode in ("pre", "start", "stop"):
        try:
            payload = json.load(sys.stdin)
        except Exception:
            payload = {}
    now = time.time()
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    if mode in ("start", "stop"):
        try:
            with open(STATE.replace(".json", ".log"), "a") as lg:
                lg.write(json.dumps({"mode": mode, "t": now, "keys": sorted(payload.keys()),
                                     "agent": {k: payload.get(k) for k in ("agent_id", "agent_name", "agent_type", "subagent_id", "description") if k in payload}}) + "\n")
        except Exception:
            pass
    with open(STATE + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = load()
        prune(state, now)
        if mode == "reset":
            state = {"live": [], "spawns": []}
            save(state)
            print("agent-budget reset")
            return
        if mode == "status":
            print(json.dumps({"live": len(state["live"]), "spawns_last_hour": len(state["spawns"]),
                              "cap": CAP, "hourly": HOURLY, "entries": state["live"]}, indent=1))
            return
        if mode == "pre":
            if payload.get("tool_name") != "Agent":
                return
            prompt = str(payload.get("tool_input", {}).get("prompt", ""))
            desc = str(payload.get("tool_input", {}).get("description", ""))
            if OVERRIDE in prompt:
                state["spawns"].append(now)
                save(state)
                return
            round1_live = any(e.get("r1") for e in state["live"])
            is_finder = bool(FINDER.search(desc))
            # Only a ROUND=1 reviewer's two finders (descriptions "Correctness/Adversarial review …")
            # ride in its slot; every other spawn sees the plain cap.
            finders_live = sum(1 for e in state["live"] if e.get("finder"))
            # The review skill spawns four subagents (standards, correctness, adversarial,
            # reconciler); they occupy their ROUND=1 reviewer's slot and other spawns ignore them.
            if is_finder and round1_live:
                effective_cap = CAP + min(4, finders_live + 1)
            else:
                effective_cap = CAP + finders_live
            if len(state["live"]) >= effective_cap:
                deny(f"agent-budget: {len(state['live'])} agents already live (cap {effective_cap}). "
                     f"Wait for a SubagentStop notification (or, when the live agents are another session's, poll `agent-budget.py status` in the background), then retry this exact spawn; or ask the user for DEV_USAGE_CAP_OVERRIDE. "
                     f"Live: {[e['d'] for e in state['live']]}")
            if len(state["spawns"]) >= HOURLY:
                deny(f"agent-budget: {len(state['spawns'])} agents spawned in the last hour (cap {HOURLY}). "
                     f"Wait until the window frees (state the wait in your next report), then retry this exact spawn; or ask the user for DEV_USAGE_CAP_OVERRIDE.")
            m = ROUND_N.search(prompt)
            if m and int(m.group(1)) > MAX_ROUNDS:
                deny(f"agent-budget: review round {m.group(1)} exceeds the cap of {MAX_ROUNDS} per PR. "
                     f"Stop the lane: list the open findings to the user; ship with follow-up tickets, or "
                     f"get DEV_USAGE_CAP_OVERRIDE for one more round.")
            if CODE_REVIEW.search(prompt) and not ROUND1.search(prompt) and not is_finder:
                deny("agent-budget: /code-review spawns two finder subagents; it is allowed only in review "
                     "round 1 (put ROUND=1 in the prompt). Later rounds use ONE plain reviewer.")
            name = str(payload.get("tool_input", {}).get("name") or "")
            state["spawns"].append(now)
            state["live"].append({"t": now, "d": desc[:60], "n": name, "sid": payload.get("session_id", ""),
                                  "r1": bool(ROUND1.search(prompt)), "finder": is_finder, "pending": True})
            save(state)
            return
        # SubagentStart/Stop carry agent_id but not the spawn name (agent_type is the subagent type),
        # so slots are bound to agent_id at start and freed by it at stop.
        aid = str(payload.get("agent_id") or "")
        if not aid:
            return
        if mode == "start":
            live = next((e for e in state["live"] if e.get("aid") == aid), None)
            if live is None:  # a spawn: bind the oldest unbound PreToolUse entry of this session
                live = next((e for e in state["live"] if e.get("pending")
                             and e.get("sid") == payload.get("session_id", "")), None)
                if live is not None:
                    live.pop("pending")
                    live["aid"] = aid
            if live is None:  # a resume of an agent whose slot was freed: it takes a slot again while it runs
                live = {"d": "resume " + str(payload.get("agent_type") or "")[:40] + " " + aid,
                        "n": "", "aid": aid, "sid": payload.get("session_id", ""),
                        "r1": False, "finder": False, "resume": True}
                state["live"].append(live)
            live["t"] = now
            tp = payload.get("transcript_path")
            if tp and payload.get("session_id"):
                live["tp"] = os.path.join(os.path.dirname(tp), payload["session_id"], "subagents", f"agent-{aid}.jsonl")
            save(state)
            return
        if mode == "stop":
            state["live"] = [e for e in state["live"] if e.get("aid") != aid]
            save(state)
            return


if __name__ == "__main__":
    main()
