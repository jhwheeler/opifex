#!/usr/bin/env python3
"""Read-only admission check before a Codex delivery child agent is spawned."""

import json
import os
import sys
import time
from pathlib import Path


def memory_available_bytes():
  for line in Path('/proc/meminfo').read_text().splitlines():
    if line.startswith('MemAvailable:'):
      return int(line.split()[1]) * 1024
  raise RuntimeError('MemAvailable is missing from /proc/meminfo')


def died_on_api_error(entry, now):
  transcript = entry.get('tp')
  if not transcript:
    return False
  try:
    path = Path(transcript)
    if now - path.stat().st_mtime < 60:
      return False
    with path.open('rb') as file:
      file.seek(0, 2)
      file.seek(max(0, file.tell() - 65536))
      last_line = file.read().strip().splitlines()[-1]
    return bool(json.loads(last_line).get('isApiErrorMessage'))
  except (OSError, ValueError, IndexError, TypeError):
    return False


def main():
  state_dir = Path(os.environ.get('OPIFEX_STATE_DIR', '~/.opifex')).expanduser()
  state_path = Path(os.environ.get('AGENT_BUDGET_STATE', state_dir / 'agent-budget.json')).expanduser()
  try:
    state = json.loads(state_path.read_text())
    now = time.time()
    live = [entry for entry in state['live']
            if now - entry['t'] < (6 * 3600 if entry.get('aid') or 'pending' not in entry else 300)
            and not died_on_api_error(entry, now)]
    spawns = [spawn for spawn in state['spawns'] if now - spawn < 3600]
    available = memory_available_bytes()
    minimum_gib = float(os.environ.get('CODEX_MIN_AVAILABLE_GIB', '2'))
    hourly_cap = int(os.environ.get('AGENT_HOURLY_CAP', '8'))
  except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
    print(f'capacity unknown: {error}; do not spawn', file=sys.stderr)
    return 2

  allowed = len(live) == 0 and len(spawns) < hourly_cap and available >= minimum_gib * 1024 ** 3
  print(json.dumps({
    'allowed': allowed,
    'claude_children_live': len(live),
    'claude_spawns_last_hour': len(spawns),
    'memory_available_gib': round(available / 1024 ** 3, 2),
    'minimum_available_gib': minimum_gib,
    'reason': 'ready for one Codex child' if allowed else 'work in root session or wait',
  }))
  return 0 if allowed else 1


if __name__ == '__main__':
  sys.exit(main())
