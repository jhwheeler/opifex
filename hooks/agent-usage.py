#!/usr/bin/env python3
"""Per-agent token ledger for Claude Code hooks.

PreToolUse(Agent): remember the spawn's tags (first line `RUN= TICKET= MODE= PHASE= NAME= PR= ROUND=`), model and effort by agent name.
SubagentStop: parse the subagent transcript, append one cumulative row to the ledger (a resumed agent appends again;
reports keep the last row per agent_id). Never blocks.
Usage: agent-usage.py pre|stop|backfill [--refresh] [dir...]|report [--run R] [--session S] [--since DAYS] [--by phase|mode|name|model|run|ticket] [--main] [--percent PLAN]|calibrate PLAN DOLLARS PERCENT
State dir: $AGENT_USAGE_DIR, else $OPIFEX_STATE_DIR, else ~/.opifex.
Ledger: <state dir>/agent-usage.jsonl. Price overrides in <state dir>/agent-usage-prices.json {"<model>": [input, output, cache_read] $ per M, "calibration": {"<plan>": dollars per 1% of weekly allowance}}.
"""
import fcntl, glob, json, os, re, sys, time
from datetime import datetime

STATE_DIR = (os.environ.get("AGENT_USAGE_DIR") or os.environ.get("OPIFEX_STATE_DIR")
             or os.path.expanduser("~/.opifex"))
LEDGER = os.path.join(STATE_DIR, "agent-usage.jsonl")
PENDING = os.path.join(STATE_DIR, "agent-usage-pending.json")
PROJECTS_DIR = os.environ.get("AGENT_USAGE_PROJECTS") or os.path.expanduser("~/.claude/projects")
PRICES = os.path.join(STATE_DIR, "agent-usage-prices.json")
TAG = re.compile(r"\b(RUN|TICKET|MODE|PHASE|PR|ROUND|NAME)\s*=\s*([^\s,;]+)")
PIPELINE_TYPES = ("pipeline-agent", "pipeline-builder")
PHASE_GUESS = [("check", "check"), ("design", "design"), ("research", "research"), ("plan", "plan"), ("audit", "audit"), ("build", "build"), ("fix", "build"),
               ("verify", "verify"), ("clerk", "clerk"),
               ("review", "review"), ("r1", "review"), ("r2", "review"), ("r3", "review"),
               ("retro", "retro"), ("bugbot", "review")]
GAP_SHORT, GAP_LONG = 300, 3600
# $ per M tokens (first-party API list, 2026-10): input, output, cache read. Writes: 5m = 1.25x input, 1h = 2x input.
PRICES_DEFAULT = {"claude-fable-5-2": (8.0, 40.0, 0.20), "claude-fable-5-1": (10.0, 50.0, 0.25),
                  "claude-opus-5-5": (4.0, 20.0, 0.20),
                  "claude-sonnet-5-5": (2.0, 10.0, 0.20), "claude-haiku-5-5": (0.10, 0.50, 0.01)}
W5, W1H = 1.25, 2.0


def price(model):
    custom = load_json(PRICES, {}).get(model or "")
    if isinstance(custom, list) and len(custom) == 3:
        return tuple(custom)
    return PRICES_DEFAULT.get(model or "", (4.0, 20.0, 0.20))


def dollars(model, inp, c5, c1h, rd, out):
    pi, po, pr = price(model)
    return (inp * pi + c5 * W5 * pi + c1h * W1H * pi + rd * pr + out * po) / 1e6


def dollars_ttl1h_delta(model, c5, rewrite_short):
    pi = price(model)[0]
    return ((W1H - W5) * c5 - W5 * rewrite_short) * pi / 1e6


def parse_ts(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def summarize(path):
    """Cumulative usage of one transcript, deduped by message.id (one API response can span several lines)."""
    reqs, seen = [], set()
    model, effort = None, None
    compactions, pre_tokens_max = 0, 0
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return None
    with fh:
        for line in fh:
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "system" and o.get("subtype") == "compact_boundary":
                compactions += 1
                pre_tokens_max = max(pre_tokens_max, (o.get("compactMetadata") or {}).get("preTokens", 0) or 0)
                continue
            if o.get("type") != "assistant":
                continue
            m = o.get("message") or {}
            u = m.get("usage")
            if not isinstance(u, dict):
                continue
            mid = m.get("id") or o.get("requestId") or o.get("uuid")
            if mid in seen:
                continue
            seen.add(mid)
            model = m.get("model") or model
            effort = o.get("effort") or effort
            cc = u.get("cache_creation") or {}
            reqs.append({
                "t": parse_ts(o.get("timestamp", "")) or 0,
                "in": u.get("input_tokens", 0) or 0,
                "c5": cc.get("ephemeral_5m_input_tokens", u.get("cache_creation_input_tokens", 0) or 0) or 0,
                "c1h": cc.get("ephemeral_1h_input_tokens", 0) or 0,
                "rd": u.get("cache_read_input_tokens", 0) or 0,
                "out": u.get("output_tokens", 0) or 0,
                "think": ((u.get("output_tokens_details") or {}).get("thinking_tokens", 0) or 0),
            })
    if not reqs:
        return None
    reqs.sort(key=lambda r: r["t"])
    tot = {k: sum(r[k] for r in reqs) for k in ("in", "c5", "c1h", "rd", "out", "think")}
    # A compaction drops the context, so the peak before it is the true one.
    ctx_max = max(pre_tokens_max, max(r["in"] + r["c5"] + r["c1h"] + r["rd"] for r in reqs))
    gaps_short = gaps_long = 0
    rewrite_short = rewrite_long = 0  # cache written by the request that follows an idle gap
    for prev, cur in zip(reqs, reqs[1:]):
        gap = cur["t"] - prev["t"]
        if GAP_SHORT < gap <= GAP_LONG:
            gaps_short += 1
            rewrite_short += cur["c5"] + cur["c1h"]
        elif gap > GAP_LONG:
            gaps_long += 1
            rewrite_long += cur["c5"] + cur["c1h"]
    usd = dollars(model, tot["in"], tot["c5"], tot["c1h"], tot["rd"], tot["out"])
    # What a 1h TTL would have changed on this agent: dearer writes, minus the post-gap rewrites it avoids.
    ttl1h_delta = dollars_ttl1h_delta(model, tot["c5"], rewrite_short)
    return {
        "model": model, "effort": effort, "requests": len(reqs),
        "input": tot["in"], "cache_write_5m": tot["c5"], "cache_write_1h": tot["c1h"], "cache_read": tot["rd"],
        "output": tot["out"], "thinking": tot["think"], "context_max": ctx_max,
        "compactions": compactions, "pre_tokens_max": pre_tokens_max,
        "started": reqs[0]["t"], "ended": reqs[-1]["t"], "duration_s": int(reqs[-1]["t"] - reqs[0]["t"]),
        "gaps_5m_60m": gaps_short, "rewrite_after_5m_60m": rewrite_short,
        "gaps_over_60m": gaps_long, "rewrite_after_60m": rewrite_long,
        "usd": round(usd, 4), "ttl1h_delta_usd": round(ttl1h_delta, 4),
    }


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def append_row(row):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(LEDGER + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with open(LEDGER, "a") as f:
            f.write(json.dumps(row) + "\n")


def guess_phase(name, tags):
    if tags.get("PHASE"):
        return tags["PHASE"].lower()
    low = (name or "").lower()
    for key, phase in PHASE_GUESS:
        if low.startswith(key) or f"-{key}" in low:
            return phase
    return ""


def name_from_transcript(path):
    base = os.path.basename(path)[len("agent-"):-len(".jsonl")]
    m = re.match(r"^a(.+)-[0-9a-f]{16}$", base)
    return m.group(1) if m else ""


def prompt_head(text):
    return " ".join(str(text).split())[:300]


def first_prompt(path):
    """The spawn prompt: the transcript's first user message."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get("type") != "user":
                    continue
                c = (o.get("message") or {}).get("content")
                if isinstance(c, list):
                    c = " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
                return str(c)
    except OSError:
        pass
    return ""


def tags_from_transcript(path):
    """Tags from the spawn prompt, the transcript's first user message."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get("type") != "user":
                    continue
                c = (o.get("message") or {}).get("content")
                if isinstance(c, list):
                    c = " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
                return {k: v for k, v in TAG.findall(str(c)[:600])}
    except OSError:
        pass
    return {}


def cmd_pre(payload):
    if payload.get("tool_name") != "Agent":
        return
    ti = payload.get("tool_input") or {}
    prompt = str(ti.get("prompt", ""))
    tags = {k: v for k, v in TAG.findall(prompt[:600])}
    if str(ti.get("subagent_type", "")).startswith(PIPELINE_TYPES) and not tags.get("RUN"):
        # An untagged pipeline spawn's dollars never reach its run's report.
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                          "permissionDecisionReason": "agent-usage: a pipeline spawn needs the run's tag line "
                          "(RUN= TICKET= MODE= PHASE=) on its first line, QA fix rounds included "
                          "(see deliver-tickets.md: Spawn tags). Retry the same spawn with it."}}))
        return
    spawn_name = ti.get("name") or tags.get("NAME")
    if tags.get("RUN") and not spawn_name:
        # Without a name the stop hook cannot join these tags to the agent; the run's report comes back empty.
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                          "permissionDecisionReason": "agent-usage: a spawn tagged RUN= needs a `name`, or NAME= on its tag line when the Agent tool has no `name` "
                          "(see deliver-tickets.md: Model and effort per step). Retry the same spawn with a name."}}))
        return
    key = spawn_name or str(ti.get("description", ""))[:60] or ti.get("subagent_type")
    pending = load_json(PENDING, {})
    pending[key] = {"t": time.time(), "tags": tags, "model": ti.get("model"), "effort": ti.get("effort"), "head": prompt_head(prompt),
                    "description": str(ti.get("description", ""))[:80]}
    # Pending entries older than a day are dead spawns.
    pending = {k: v for k, v in pending.items() if time.time() - v.get("t", 0) < 86400}
    save_json(PENDING, pending)


def cmd_stop(payload):
    path = payload.get("agent_transcript_path")
    if not path:
        return
    s = summarize(path)
    if not s:
        return
    # SubagentStop carries the subagent type, not the spawn name: match the spawn by its prompt's opening.
    pending = load_json(PENDING, {})
    head = prompt_head(first_prompt(path))
    name, pend = "", {}
    if head:
        for key, entry in pending.items():
            if entry.get("head") == head:
                name, pend = key, entry
    if not name:
        for r in read_ledger():
            if r.get("agent_id") == payload.get("agent_id") and r.get("name") and r.get("name") != payload.get("agent_type"):
                name = r["name"]
    name = name or tags_from_transcript(path).get("NAME") or payload.get("agent_type") or name_from_transcript(path)
    if not pend:
        pend = pending.get(name, {})
    tags = pend.get("tags", {})
    prev = {}
    if not tags:  # a resume long after the spawn: inherit the agent's tags from its earlier row
        for r in read_ledger():
            if r.get("agent_id") == payload.get("agent_id"):
                prev = r
        if not prev.get("run"):
            tags = tags_from_transcript(path)
    row = {"t": time.time(), "session_id": payload.get("session_id"), "agent_id": payload.get("agent_id"),
           "name": name, "run": tags.get("RUN", prev.get("run", "")), "ticket": tags.get("TICKET", prev.get("ticket", "")), "mode": tags.get("MODE", prev.get("mode", "")),
           "phase": guess_phase(name, tags) or prev.get("phase", ""), "pr": tags.get("PR", prev.get("pr", "")),
           "round": tags.get("ROUND", prev.get("round", "")),
           "requested_model": pend.get("model") or prev.get("requested_model"), "requested_effort": pend.get("effort") or prev.get("requested_effort"),
           "effort": payload.get("effort") or s.get("effort"), "source": "hook", "transcript": path}
    row.update(s)
    append_row(row)


def cmd_backfill(dirs):
    refresh = "--refresh" in dirs
    dirs = [d for d in dirs if d != "--refresh"]
    if not dirs:
        dirs = [PROJECTS_DIR]
    last = {}
    for r in read_ledger():
        last[r.get("agent_id")] = r
    n = 0
    for d in dirs:
        for path in glob.glob(os.path.join(d, "**", "subagents", "agent-*.jsonl"), recursive=True):
            agent_id = os.path.basename(path)[len("agent-"):-len(".jsonl")]
            prev = last.get(agent_id)
            if prev and not (refresh and (os.path.getmtime(path) > prev.get("t", 0) - 5
                                          or (not prev.get("run") and tags_from_transcript(path).get("RUN")))):
                continue
            s = summarize(path)
            if not s:
                continue
            name = name_from_transcript(path)
            session_id = os.path.basename(os.path.dirname(os.path.dirname(path)))
            keep = dict(prev or {})
            if not keep.get("run"):
                t = tags_from_transcript(path)
                if t.get("RUN"):
                    keep.update({"run": t["RUN"], "ticket": t.get("TICKET", ""), "mode": t.get("MODE", ""),
                                 "phase": guess_phase(name, t), "pr": t.get("PR", ""), "round": t.get("ROUND", "")})
            row = {"t": time.time(), "session_id": session_id, "agent_id": agent_id, "name": name,
                   "run": keep.get("run", ""), "ticket": keep.get("ticket", ""), "mode": keep.get("mode", ""), "phase": keep.get("phase") or guess_phase(name, {}),
                   "pr": keep.get("pr", ""), "round": keep.get("round", ""), "requested_model": keep.get("requested_model"),
                   "requested_effort": keep.get("requested_effort"), "effort": s.get("effort"),
                   "source": "refresh" if prev else "backfill", "transcript": path}
            row.update(s)
            append_row(row)
            n += 1
    print(f"backfilled {n} agents into {LEDGER}")


def read_ledger():
    rows = []
    try:
        with open(LEDGER) as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except Exception:
                    pass
    except OSError:
        pass
    return rows


def cmd_report(argv):
    opts = {"--by": "phase"}
    i = 0
    while i < len(argv):
        if argv[i] in ("--run", "--session", "--since", "--by", "--percent") and i + 1 < len(argv):
            opts[argv[i]] = argv[i + 1]
            i += 2
        elif argv[i] == "--main":
            opts["--main"] = True
            i += 1
        else:
            i += 1
    rows = read_ledger()
    last = {}
    for r in rows:  # keep the last (cumulative) row per agent
        last[r.get("agent_id")] = r
    rows = list(last.values())
    # SubagentStop fires on a resume but can run before the transcript flushes, so re-summarise any transcript newer than its row.
    refreshed = 0
    for r in rows:
        path = r.get("transcript")
        try:
            if path and os.path.getmtime(path) > r.get("t", 0) - 5:  # the stop hook can fire before the transcript flushes
                s = summarize(path)
                if s and s["requests"] > r["requests"]:
                    r.update(s)
                    r["t"] = time.time()
                    r["source"] = "refresh"
                    append_row(r)
                    refreshed += 1
        except OSError:
            pass
    if refreshed:
        print(f"(refreshed {refreshed} resumed agents from their transcripts)")
    if "--run" in opts:
        rows = [r for r in rows if r.get("run") == opts["--run"]]
    if "--session" in opts:
        rows = [r for r in rows if str(r.get("session_id", "")).startswith(opts["--session"])]
    if "--since" in opts:
        cutoff = time.time() - float(opts["--since"]) * 86400
        rows = [r for r in rows if (r.get("ended") or r.get("t") or 0) >= cutoff]
    if opts.get("--main"):
        rows += main_session_rows(opts, rows)
    if not rows:
        print("no ledger rows match")
        return
    by = opts["--by"]
    groups = {}
    for r in rows:
        key = r.get(by) or (r.get("name") if by == "phase" else "") or "?"
        g = groups.setdefault(key, {"agents": 0, "requests": 0, "input": 0, "write": 0, "read": 0, "output": 0,
                                    "usd": 0.0, "ttl": 0.0, "gaps": 0, "ctx": 0, "cmp": 0, "me": set()})
        g["agents"] += 1
        g["requests"] += r["requests"]
        g["input"] += r["input"]
        g["write"] += r["cache_write_5m"] + r["cache_write_1h"]
        g["read"] += r["cache_read"]
        g["output"] += r["output"]
        g["usd"] += dollars(r.get("model"), r["input"], r["cache_write_5m"], r["cache_write_1h"], r["cache_read"], r["output"])
        g["ttl"] += dollars_ttl1h_delta(r.get("model"), r["cache_write_5m"], r["rewrite_after_5m_60m"])
        g["gaps"] += r["gaps_5m_60m"]
        g["ctx"] = max(g["ctx"], r["context_max"], r.get("pre_tokens_max", 0))
        g["cmp"] += r.get("compactions", 0)
        g["me"].add(f"{(r.get('model') or '?').removeprefix('claude-')}/{r.get('effort') or '?'}")
    total = sum(g["usd"] for g in groups.values()) or 1
    print(f"{by:<22}{'agents':>7}{'reqs':>7}{'write M':>9}{'read M':>9}{'out M':>8}{'$':>8}{'share':>7}{'1h Δ $':>8}{'gaps':>6}{'ctx k':>7}{'cmp':>5}  model/effort")
    for key, g in sorted(groups.items(), key=lambda kv: -kv[1]["usd"]):
        print(f"{str(key)[:21]:<22}{g['agents']:>7}{g['requests']:>7}{g['write']/1e6:>9.2f}{g['read']/1e6:>9.1f}"
              f"{g['output']/1e6:>8.2f}{g['usd']:>8.0f}{100*g['usd']/total:>6.0f}%{g['ttl']:>8.0f}"
              f"{g['gaps']:>6}{g['ctx']/1e3:>7.0f}{g['cmp']:>5}  {','.join(sorted(g['me']))}")
    cal = load_json(PRICES, {}).get("calibration", {})
    pct = ""
    plan = opts.get("--percent")
    if plan and cal.get(plan):
        pct = f" ≈ {total / cal[plan]:.1f}% of the {plan} weekly allowance (calibrated ${cal[plan]:.2f} per 1%)"
    print(f"\n{len(rows)} agents, ${total:.0f} at first-party API list prices{pct}. "
          f"'1h Δ $' = what a 1h subagent cache TTL would have added (negative = saved); "
          f"'gaps' = idle gaps of 5–60 min a 1h TTL would have bridged; 'ctx k' is the peak before any compaction, 'cmp' the auto-compactions; 'model/effort' is what each agent actually ran at. Add --main to include the orchestrator session itself.")


def wrote_state(path, run):
    """Whether a main transcript edited thoughts/<run>/state.md (a session that only triages QA spawns nothing)."""
    needle = f"{run}/state.md"
    # A redirect, tee or sed -i into the file; a read (head, grep, stat) does not count.
    shell_write = re.compile(r"(>>?|\btee\s+(-a\s+)?|\bsed\s+-i[^|;&]*\s)\s*\S*" + re.escape(needle))
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if needle not in line:
                    continue
                try:
                    content = json.loads(line).get("message", {}).get("content")
                except ValueError:
                    continue
                for block in content if isinstance(content, list) else []:
                    if not isinstance(block, dict) or block.get("type") != "tool_use":
                        continue
                    ti = block.get("input") or {}
                    if block.get("name") in ("Edit", "Write", "MultiEdit") and str(ti.get("file_path", "")).endswith(needle):
                        return True
                    if block.get("name") == "Bash" and shell_write.search(str(ti.get("command", ""))):
                        return True
    except OSError:
        pass
    return False


def main_session_rows(opts, agent_rows=()):
    """Rows for the orchestrator (main) transcripts: the sessions the run's agents were spawned from or that wrote its
    state.md, or --session/--since."""
    rows = []
    sid = opts.get("--session", "")
    run_sessions = {r.get("session_id") for r in agent_rows if r.get("session_id")} if opts.get("--run") else set()
    for path in glob.glob(os.path.join(PROJECTS_DIR, "*", "*.jsonl")):
        session = os.path.basename(path)[:-len(".jsonl")]
        if sid and not session.startswith(sid):
            continue
        if not sid and opts.get("--run") and session not in run_sessions and not wrote_state(path, opts["--run"]):
            continue
        if not sid and not opts.get("--run") and "--since" in opts and os.path.getmtime(path) < time.time() - float(opts["--since"]) * 86400:
            continue
        if not sid and not opts.get("--run") and "--since" not in opts:
            continue
        s = summarize(path)
        if not s:
            continue
        row = {"agent_id": "main-" + session, "session_id": session, "name": "orchestrator", "run": opts.get("--run", ""),
               "ticket": "", "phase": "orchestrator", "pr": "", "round": "", "effort": s.get("effort")}
        row.update(s)
        rows.append(row)
    return rows


def cmd_calibrate(argv):
    if len(argv) < 3:
        print("usage: calibrate PLAN DOLLARS PERCENT  (ledger dollars the run consumed, and the /usage percent it moved)")
        return
    plan, dollars, percent = argv[0], float(argv[1]), float(argv[2])
    cfg = load_json(PRICES, {})
    cal = cfg.setdefault("calibration", {})
    cal[plan] = round(dollars / percent, 3)
    save_json(PRICES, cfg)
    print(f"{plan}: ${cal[plan]} per 1% of weekly allowance")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "pre"
    if mode in ("pre", "stop"):
        try:
            payload = json.load(sys.stdin)
        except Exception:
            return
        try:
            (cmd_pre if mode == "pre" else cmd_stop)(payload)
        except Exception as e:  # a ledger failure must never block the agent
            try:
                with open(os.path.join(STATE_DIR, "agent-usage.err"), "a") as f:
                    f.write(f"{time.time()} {mode} {e!r}\n")
            except Exception:
                pass
        return
    if mode == "backfill":
        cmd_backfill(sys.argv[2:])
    elif mode == "report":
        cmd_report(sys.argv[2:])
    elif mode == "calibrate":
        cmd_calibrate(sys.argv[2:])
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
