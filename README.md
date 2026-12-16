# Opifex

A ticket delivery pipeline for [Claude Code](https://code.claude.com), with a Codex adapter. One orchestrator runs a set of tickets in parallel lanes, each in one of two modes:

- **Normal:** a ticket check, an Opus build, then the Bugbot loop.
- **Deep:** a design agent, a question gate, a plan with a spec-writing audit, a plan gate, an Opus build, Bugbot, then up to three review rounds.

Each run ends with one QA page, one cost report and one retro, whose accepted edits come back into this repo with a prediction the next retro checks.

## What's here

| Path                          | What                                                                                                                                                                                         |
| ----------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `commands/deliver-tickets.md` | The orchestrator: modes, gates, briefs, the agent budget, adopt, retro and hand-off                                                                                                          |
| `agents/`                     | `pipeline-builder` (Opus, high effort) and `pipeline-builder-max` (Opus, max effort, for a first money build)                                                                                |
| `skills/qa-checklist/`        | The QA page: checklist format, the page template, and `qa-plan.mjs`, which picks the standing checks a diff touches from the repo's QA manifest (`docs/qa-manifest/`, or `$QA_MANIFEST_DIR`) |
| `hooks/agent-budget.py`       | Caps live agents, spawns per hour and review rounds per PR                                                                                                                                   |
| `hooks/agent-usage.py`        | Records each spawn's tags and, when it stops, prices its transcript into a per-run ledger (`report --run <run> --by phase --main`)                                                           |
| `skills/deliver-tickets/`     | Codex adapter: follows the same command and project profile, resumes the same state file, and checks Claude's agent budget and available memory before a Codex spawn                         |

## The project profile

Opifex holds the rules; each repo it runs in holds its own facts in `.claude/opifex.md`, which the command and the QA skill read first. Keep it short, one section each:

- **Repo:** GitHub repo, default branch, branch naming, PR template and conventions, the names file for tickets.
- **Roles:** who the user is (the name a brief's `for <user>` calls carry), the QA tester, who hands over PRs and with which skill.
- **Tracker:** ticket id formats, how to read a ticket and write a comment or a status, the status ids (PR up, QA, failed, accepted, past QA).
- **QA host:** the server that renders briefs and QA pages, its routes and its marks, check, sync and blob endpoints.
- **Test sites:** dev and preview URLs, what only dev can test, what previews never receive, which vendor webhooks need repointing.
- **Environment:** the worktree recipe, the generate command and the test-env prefix verbatim, the dev-server command, Playwright and theme settings, the route-file pattern.
- **Checks:** the extra mechanical checks, typed fixture factories (yes or no), the validation commands.
- **Census, manifest, guides:** the census directory and the state kinds it tracks, the QA manifest directory, domain guides that are mandatory inputs, feature flags.
- **Money:** the money domains, vendor facts every plan bakes in, copy-by-state cases, QA account-state dimensions, the lean-lane material-path pattern, production-write kinds, SQL tools that need a schema file.
- **CI and Bugbot:** the Bugbot workflow, trigger comment, account, labels and replies, where each run's cost is read, known flakes, the migration-order check.
- **Migrations:** how a migration is created and shipped, and what can race at release.

Every step but the build runs as the `pipeline-agent` subagent type, in `agents/`. The hooks keep their state in `$OPIFEX_STATE_DIR` (default `~/.opifex`).

## Install

As a plugin, its commands and agents take the plugin's prefix (`/opifex:deliver-tickets`, `opifex:pipeline-builder`):

```sh
claude plugin marketplace add jhwheeler/opifex
claude plugin install opifex@opifex
```

To keep the bare names, link the files into your user directory instead:

```sh
ln -s ~/projects/opifex/commands/deliver-tickets.md ~/.claude/commands/
mkdir -p ~/.claude/agents && ln -s ~/projects/opifex/agents/*.md ~/.claude/agents/
ln -s ~/projects/opifex/skills/qa-checklist ~/.claude/skills/
```

and add the hooks to `~/.claude/settings.json`, as `hooks/hooks.json` lists them, with `~/projects/opifex/hooks/` in place of `${CLAUDE_PLUGIN_ROOT}/hooks/`.

For Codex, link the reusable skill from this checkout:

```sh
mkdir -p ~/.codex/skills
ln -s "$(pwd)/skills/deliver-tickets" ~/.codex/skills/deliver-tickets
```

Run `$deliver-tickets <ticket>:normal|deep ...` or `$deliver-tickets resume thoughts/<run>`. Each project still supplies `.claude/opifex.md` and its own agent instructions. Codex reads Claude's cap state, but Claude's hook cannot see Codex children; the adapter therefore permits at most one Codex child, and only while Claude has none live.

## License

MIT
