#!/usr/bin/env node
// Lists the standing QA checks (the repo's docs/qa-manifest/*.json, or $QA_MANIFEST_DIR) whose paths a diff touches.
// Usage: node qa-plan.mjs <base> [--head <ref>] [--repo <path>] [--json]
//        node qa-plan.mjs --carry <checklist.json> --run <id> --head <new sha> [--keep <id,id>] [--repo <path>] [--write]
// --carry diffs the run's sha against the new one and keeps the passes of steps whose check the fix can't reach,
// plus the steps --keep names (the ones the fix's verifier cleared).
import { execFileSync } from 'node:child_process';
import { readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';

const TEST_FILE = /\.(spec|test)\.[cm]?[jt]s$/;

function parseArgs(argv) {
  const options = { base: null, head: 'HEAD', repo: '.', json: false, write: false, keep: '' };
  const valued = {
    '--repo': 'repo',
    '--head': 'head',
    '--carry': 'carry',
    '--run': 'run',
    '--keep': 'keep',
  };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--json') options.json = true;
    else if (argv[i] === '--write') options.write = true;
    else if (valued[argv[i]]) {
      i++;
      options[valued[argv[i - 1]]] = argv[i];
    } else if (!argv[i].startsWith('--') && options.base === null) options.base = argv[i];
    else return null;
  }
  if (!options.repo || !options.head) return null;
  if (options.carry)
    return options.run && options.head !== 'HEAD' && !options.base ? options : null;
  return options.base && !options.write && !options.keep ? options : null;
}

function changedFiles(repo, base, head) {
  // --no-renames lists a moved file under its old path too, and manifests name the old one.
  const out = execFileSync('git', ['diff', '--name-only', '--no-renames', `${base}...${head}`], {
    cwd: repo,
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  return out.split('\n').filter(Boolean);
}

/** `*` stays inside one path segment, `**` crosses segments; a path with neither matches exactly. */
function globToRegExp(glob) {
  const source = glob
    .split(/(\*\*\/|\*\*|\*)/)
    .map((part) => {
      if (part === '**/') return '(?:.*/)?';
      if (part === '**') return '.*';
      if (part === '*') return '[^/]*';
      return part.replace(/[.+?^${}()|[\]\\]/g, '\\$&');
    })
    .join('');
  return new RegExp(`^${source}$`);
}

function loadManifests(repo) {
  const dir = process.env.QA_MANIFEST_DIR ?? join(repo, 'docs/qa-manifest');
  return readdirSync(dir)
    .filter((file) => file.endsWith('.json'))
    .sort()
    .map((file) => JSON.parse(readFileSync(join(dir, file), 'utf8')));
}

function buildPlan(manifests, files) {
  const plan = { human: [], screenshot: [], spec: [] };
  for (const manifest of manifests) {
    for (const check of manifest.checks) {
      const patterns = (check.paths ?? []).map(globToRegExp);
      const spec = typeof check.decidedBy === 'object' ? check.decidedBy?.spec : null;
      // A changed test file puts no behaviour at risk, except the spec that decides this check.
      const matched = files.filter(
        (file) =>
          file === spec ||
          (!TEST_FILE.test(file) && patterns.some((pattern) => pattern.test(file))),
      );
      if (matched.length === 0) continue;
      const entry = {
        id: check.id,
        name: check.name,
        area: manifest.area,
        group: check.group,
        matched,
      };
      if (spec) plan.spec.push({ ...entry, spec, specChanged: files.includes(spec) });
      else if (check.decidedBy === 'screenshot') plan.screenshot.push(entry);
      else plan.human.push(entry);
    }
  }
  return plan;
}

function printList(title, entries, suffix = () => '') {
  console.log(`\n${title} (${entries.length})`);
  if (entries.length === 0) console.log('  none');
  for (const entry of entries) {
    console.log(`  ${entry.name} [${entry.id}]: ${entry.matched.join(', ')}${suffix(entry)}`);
  }
}

/** The run's `carried` after a fix: earlier passes count only for steps whose check the fix's diff doesn't select. */
function carryRun(run, plan, newSha, cleared) {
  const reached = new Set([...plan.human, ...plan.screenshot, ...plan.spec].map((e) => e.id));
  const kept = (run.groups ?? [])
    .filter((g) => !g.reference)
    .flatMap((g) => g.steps ?? [])
    .filter((s) => cleared.has(s.id) || (s.check && !reached.has(s.check)))
    .map((s) => s.id);
  const carried = {};
  for (const [sha, ids] of Object.entries({ ...run.carried, [run.sha]: kept })) {
    const still = ids.filter((id) => kept.includes(id));
    if (sha !== newSha && still.length) carried[sha] = still;
  }
  return carried;
}

const options = parseArgs(process.argv.slice(2));
if (!options) {
  console.error(
    'Usage: node qa-plan.mjs <base> [--head <ref>] [--repo <path>] [--json]\n' +
      '       node qa-plan.mjs --carry <checklist.json> --run <id> --head <new sha> [--keep <id,id>] [--repo <path>] [--write]',
  );
  process.exit(2);
}
const repo = resolve(options.repo);

let checklist;
let run;
if (options.carry) {
  checklist = JSON.parse(readFileSync(options.carry, 'utf8'));
  run = (checklist.runs ?? []).find((r) => r.id === options.run);
  if (!run?.sha) {
    console.error(`${options.carry}: no run "${options.run}" with a sha`);
    process.exit(1);
  }
  options.base = run.sha;
  options.head = execFileSync('git', ['rev-parse', '--verify', `${options.head}^{commit}`], {
    cwd: repo,
    encoding: 'utf8',
  }).trim();
}

let files;
try {
  files = changedFiles(repo, options.base, options.head);
} catch (error) {
  console.error(
    `git diff ${options.base}...${options.head} failed in ${repo}: ${String(error.stderr ?? error.message).trim()}`,
  );
  process.exit(1);
}

const plan = buildPlan(loadManifests(repo), files);

if (options.carry) {
  const cleared = new Set(options.keep.split(',').filter(Boolean));
  const steps = new Set((run.groups ?? []).flatMap((g) => g.steps ?? []).map((s) => s.id));
  const unknown = [...cleared].filter((id) => !steps.has(id));
  if (unknown.length) {
    console.error(`--keep: no step ${unknown.join(', ')} in run "${run.id}"`);
    process.exit(1);
  }
  const carried = carryRun(run, plan, options.head, cleared);
  const kept = new Set(Object.values(carried).flat()).size;
  if (options.write) {
    run.sha = options.head;
    if (kept) run.carried = carried;
    else delete run.carried;
    writeFileSync(options.carry, JSON.stringify(checklist, null, 2) + '\n');
  }
  console.log(
    JSON.stringify({ run: run.id, base: options.base, head: options.head, carried }, null, 2),
  );
  console.log(
    `${kept} steps keep their earlier passes; the fix's diff selects ${plan.human.length + plan.screenshot.length + plan.spec.length} checks`,
  );
} else if (options.json) {
  console.log(
    JSON.stringify({ base: options.base, repo, changedFiles: files.length, ...plan }, null, 2),
  );
} else {
  console.log(`QA plan for ${options.base}...${options.head}: ${files.length} changed files`);
  printList('QA tester', plan.human);
  printList('Agent screenshots', plan.screenshot);
  printList(
    'Covered by specs',
    plan.spec,
    (entry) => ` | spec ${entry.spec} (${entry.specChanged ? 'spec changed' : 'spec not changed'})`,
  );
}
