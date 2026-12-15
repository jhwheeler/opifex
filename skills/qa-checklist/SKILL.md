---
name: qa-checklist
description: Builds the shared QA checklist page (served by the project's QA host; the QA tester and the developer mark Pass/Fail with notes and screenshots) from PR QA checklists and the QA manifest, updates it when a fix lands, and syncs the marks to each Linear ticket as a QA-results comment plus a status move. Use at the /deliver-tickets hand-off, when asked for a QA page, or when asked to sync QA results.
---

# QA checklist page

Read the project profile first, `.claude/opifex.md` at the repo root, as the remote default branch has it (`git show origin/HEAD:.claude/opifex.md` after a fetch): its QA host, roles, tracker statuses, test sites and names file are what "the profile's X" below means.

A QA page is a `checklist.json` (plus optional `sql/*.sql` files) in `thoughts/<run>/qa/<slug>/` of the main checkout. The profile's QA host serves it at its QA route and stores the marks itself, so editing the JSON never resets a mark and needs no publishing: open pages pick up the change within seconds. Pages built before the host existed (the profile gives the date) are Claude artifacts built from `page.html` and keep their marks there until they close.

The page shows three panes: a rail with the QA tester / developer / All lanes, the release line and every ticket by name; one group of steps; and the focused step's account and SQL. It explains its own use, so the checklist carries no instructions on marking, skipping or links.

## Data

`checklist.json` (shape in `checklist.example.json`): `title` (`<Project> QA <D Month>`), `summary` (one sentence per ticket on what changed; name tickets by their bare id, the page writes the name), optional `short` (the word in the QA host's SQL folder link, default the folder name), optional `before` and `beforeLede` (the developer's prep steps), optional `after` and `afterLede` (the developer's steps once the QA tester finishes, such as pointing a webhook back; once every run on the page has passed, the QA host's agenda asks for the first unpassed one), optional `setup` (`{h, p?, items[]}` blocks), `accounts[]`, optional `links` (`{pr, ticket}`, URL templates with `{n}` and `{id}` from the profile; only `page.html` reads them), and `runs`, one per ticket: `id`, `ticket`, `prs`, `where`, `whereUrl`, `sha`, `title`, `lede`, `groups[]` of `{id, title, lede, owner?, sql?, steps[]}`. A step is `{id, t, d, e, who?, sql?, asks?, check?, release?}`: title, what to do, what to expect; `who: "Developer"` puts it in the developer's lane; `sql` lists files in `sql/` (names without `.sql`); `asks` lists SQL placeholder names (below) the QA tester saves on that step, put on the step where the account is made; `check` is the id of the QA manifest check it runs. Text fields are HTML written by us.

- **Labels.** The page labels each step with its ticket's `short` word from the profile's names file and its position in the ticket ("Renewal 3"), coloured by ticket. Name every ticket in the names file before building. Step ids stay hidden keys: short, unique within a ticket, **never reused or renumbered**; a step whose meaning changes gets a new id. Labels may shift when steps are added; marks don't.
- **Step links.** A step id in `<code>` (`<code>t11</code>`, or `<code>APP-102:t11</code>` across tickets, `<code>prep:q1</code>` for prep) becomes a labelled link. A ticket id becomes "Name (<id>)"; a PR number in a run's `prs` links to GitHub.
- **SQL.** Every SQL block is a file in `sql/`, opening with `\set ON_ERROR_STOP on` and the `\set` values it needs. The side pane shows a Copy button for running the file from the QA host's folder link (the profile's) and one per statement with the values filled in. A value only the QA tester knows (an account's email or id) is a placeholder, `\set qa_email '<Gift Recipient email>'`, named for one account's one value and spelled the same in every file and `asks`: the step shows a field for it, the value saved there fills every statement's Copy on the page, and the folder file keeps the placeholder for the developer to edit. Never put SQL in step text. A query worth keeping moves to the profile's query catalog.
- **Release split, banner, `onDev`.** `release: "after"` on a step, group or run marks steps that can be tested after the release. The release line counts every other step, in runs that are on dev, passed on its run's current `sha`. `onDev: false` keeps a dev-only run (Where the QA tester tests) whose PRs are not all merged into dev out of it.
- **Recipes.** `reference: true` on a run or group: steps other steps link to, with no marks and no counts.
- **Accounts.** `accounts[]` of `{id, name, what, steps[], asks?}`: an account more than one step needs; `steps` in running order (`"s1"` or `"APP-102:u2"`), the first being the step that makes it. `name` is who the account is, in two or three words people remember ("Gift Recipient", "Yearly Member", "Failing Card"), never a code like "C3" or "Y1", and steps call the account by that name. A placeholder that starts with the name (`<Gift Recipient email>`) is the account's: its field shows on the account's first step and in the account pane, so the QA tester saves it where she makes the account; `asks` adds others. The page shows each account's line of stops beside its steps and an account map (accounts against tickets).

Marks, in the QA host's store: per step `{key: "<ticket>:<id>" | "prep:<id>", status: pass|fail|skip|null, note, images, by, at, sha}`, an `events` history (kind `mark`, `note`, `image`), and `syncs` per ticket. A mark whose `sha` differs from its run's `sha` shows as "test again" and does not count as passed, unless it is a pass the run's `carried` keeps: `{"<earlier sha>": ["<step id>", ...]}`, written by `qa-plan.mjs --carry`.

## Fewer steps: decide what a person must see before writing any step

No page at all for a run whose PRs serve only sample data or have no caller yet: the QA tester checks real data, so the first page waits for the ticket that makes it visible.

1. **Start from the QA manifest** (the profile's manifest directory). `node ~/.claude/skills/qa-checklist/qa-plan.mjs <base>` in the PR's worktree (with `QA_MANIFEST_DIR` set when the manifest is not `docs/qa-manifest/`) lists the manifest checks the diff touches: the QA tester's, agent screenshots, and those a spec decides. The QA tester's become steps with `check` set and the manifest's text; screenshots go to the builder; spec-decided ones get no step.
2. **A step earns its place.** It checks what specs cannot: a rendered state, a real vendor flow, money or access on a flow members use today, a cross-system effect. A move-only refactor gets a smoke set, one path per surface.
3. **One behaviour, one step**, even when several PRs touch it.
4. **Accounts first.** List every account the page needs across all tickets, starting from the manifest's setups; reuse each after its last step; batch SQL into one file.
5. **Reachable as written.** A step that starts on a gated page is checked against the UI's own gates (an option shown to some accounts only, say) and the standing gates the profile lists, before it goes out. Every reviewer's or verifier's list of QA steps that cannot be reached as written is an input to the build: rewrite or drop each step on it.
6. **Done is not owed.** A step for a prod action reads the ticket's comments and the run's logs first and says what is already done.
7. **Developer steps earn their place too.** A developer step goes on the page only when no spec pins it and a fail would hold the release, and its text ends with one line on what is lost if it is skipped. Every other developer check goes in the PR body's developer list.

The QA host's check (the profile's check endpoint, `{ errors, warnings, summary }`) warns past the budget (15 steps a ticket unless the run has `"big": true`; 60 words a step) and errors past 90 words a step (move the rest to a recipe or a `sql/` file), on SQL in step text, on a developer step that doesn't say why it needs the developer, on an intro that explains the page, and on a single-use account (steps three or more accounts list are setup and don't count). A new check that recurs goes into the manifest (one file per area) in the same PR.

## Where the QA tester tests

A deploy preview, not dev, so they can test while the developer is offline.

- **One PR, or a stack:** the preview of the PR (a stack's top PR holds the whole stack).
- **Several PRs in one run** (a payments batch, or steps that would repeat across PRs): a batch base branch that merges to dev as one. Create `batch/<run>-<slug>` from the default branch, push it, and open its PR to dev, titled with the tickets' names, listing its PRs and the merge order. Point each PR at it with `gh pr edit <n> --base batch/<run>-<slug>`, so each is reviewed on its own diff. The developer merges each PR into the batch branch once its review is clean; an agent merges only when the developer says so. Conflicts between the PRs are resolved once, in the batch branch. The batch PR's preview is the test site, so a PR is on it once it is merged in. Fixes land on the batch branch, as a commit or a PR into it. The batch PR merges to dev when QA passes.
- **Webhooks.** A vendor that sends sandbox events to one endpoint, normally dev (the profile lists them, with the runs that depend on each and its preview path): a run whose steps depend on its events gets two developer steps. A `before` step: "In the vendor's sandbox, note the webhook endpoint's current URL in this step's note, then edit that endpoint's URL to `<preview><path>`". Edit the existing endpoint, never add one, so its signing secret still matches. An `after` step: "Point the endpoint back to the URL noted in <code>prep:<id></code>".
- **Dev only:** a change the QA tester can only reach through dev (the profile lists what is). Such a run gets `onDev: false` until every PR of it is merged into dev and that deploy is published. Set it from `gh pr view <n> --json state,baseRefName`, never from memory. A step that can only run on dev once its PR merges (a cron send, say) is never put in a preview run, even when the rest of its ticket is tested on the preview: it goes in a dev-only run of its own.

## PR QA lists

The page is where steps are written in full; a PR's QA section is the list of what to check. Its "For QA" and "For developer" lists give one line per behaviour (what is checked, on which surface, and the release or account condition that matters), no clicks, values or commands. The builder writes what each line leaves out (account and state, expected values, commands) under `## QA details` in its build file, `thoughts/<run>/build-<ticket>.md`. A developer check that stays off the page (Fewer steps, step 7) keeps its full text in the PR, since the PR is its only home. Deploy and rollout steps go on the page in the developer's lane, in the order they happen across the run's PRs (the page is the deploy runbook); the PR's deploy section links there.

Once the page is up, each PR's QA section starts with its link, and a fix that changes a step edits the page only; a PR line changes only when the behaviour it names does.

## Build

1. Folder `thoughts/<run>/qa/<slug>/` in the main checkout (never a temp directory).
2. Write `checklist.json` per the two sections above, from each PR's "For QA" and "For developer" lists (PR QA lists), the `## QA details` of each build file, `qa-plan.mjs` and the plan's QA-fixture table; an adopted PR has no build file, so its details come from its diff and its author's notes. Each step must be decidable by its reader alone: where, which account and in what state, the exact clicks, and the expected result with real values. A step is at most 60 words and five actions. It starts from a named account in a stated state, set up in its own text or the accounts list, never "the state after step N" (a QA tester who has changed the account since cannot get back to it). An expected value read in a vendor's dashboard names the field and the page it is on, and only fields that page shows.
   - **What release needs.** A step is `release: "after"` only when a fail would not hold the release: behind a flag that stays off in production, needing something only production has after the release, or a developer's follow-up check. A step that moves money, changes access, sends users email, migrates data or covers a flow members use today stays before release; when unsure, leave it before. The split is the developer's call: list it in the hand-off message.
   - Run the QA host's check once the file is in place; clear every error, and fix or explain each warning in the hand-off.
3. Set each run's `where`, `whereUrl` and `sha` for its test site (Where the QA tester tests). `sha` is the commit it serves: the preview PR's `headRefOid` once its deploy reads Ready; for a dev-only run, `origin/dev` once that deploy is published.
4. The page is live at the QA host's QA route as soon as the file exists. Put the link in `state.md`, the hand-off message and the top of each PR's QA section.
5. Move each ticket on the page to the profile's QA status, by id, checking `state` in the response (a name silently no-ops). Leave a ticket that is already past it (the profile lists those statuses).

## When a fix lands

The fix's verifier writes, per marked step, whether the diff can change what the step observes. Run `node ~/.claude/skills/qa-checklist/qa-plan.mjs --carry <checklist.json> --run <id> --head <new sha> --keep <ids the verifier cleared> --write` in a checkout that has both commits, without asking the user which passes to keep. It sets the run's `sha` and its `carried`: a step whose `check` the fix's diff doesn't select, or that `--keep` names, keeps its pass; every other step marked on an older commit, and every failed step, asks to be tested again, and the page's "Test again" view lists them. Give a step a new id only when its expected result changes, and append its earlier version to the step's `was` list (oldest first: `{at, why, id, t?, d?, e?}`, with `at` a full ISO time, `id` the old id, and the old text of each field that changed). A reworded step that keeps its id gets a `was` entry without `id`. Give a step added after QA started `added` (an ISO time). The page then tags it Changed or New, puts it in Test again, and shows the old text with the mark made under the old id, so the QA tester doesn't read the page again from the start and the retro keeps the old wording. Never drop an old step's text. Run the QA host's check again. On a batch branch, use the batch PR's new head. Passes on a preview stand once its PRs merge to dev; the run keeps the preview's `sha`. When the last PR of an `onDev: false` run merges into dev, remove the flag and set the run's `where`, `whereUrl` and `sha` for dev. Move a ticket whose fix answers a failed QA back to the QA status. Say in the hand-off message which runs need retesting.

## Sync to Linear

Run when asked to "sync QA".

1. Check the PRs of every `onDev: false` run and update the page as above when one has merged. Read the marks from the QA host's marks endpoint (`{marks, events, syncs, findings}`; a finding is a problem the tester added outside the steps, marked under `<ticket>:F<id>`) and `checklist.json`. For a page built before the host, read its artifact database instead (marks, events, syncs, as that page's version of this skill describes).
2. Per ticket, skip when no event is newer than its sync's `last_at`. Otherwise post one Linear comment with the profile's tracker comment call (key never echoed). Refer to steps by label ("Renewal 3"), not id:
   ```
   **QA results**, round <k> on `<sha 10>` (<where>) · <page link> · <PR links> · <mode> mode
   - Passed: <n> of <m> QA steps (<names>), <n> of <m> developer steps
   - Before release: <n> of <m> passed, only when the ticket has `release: "after"` steps; `m` is every other step of the ticket, skipped ones included
   - FAILED <label> <step title>: "<note>" (<name>), followed by its screenshots
   - Note on <label> <step title>: "<note>" (<name>), for a passed or unmarked step whose note was written on the current `sha`
   - Test again (marked on an older commit): <label>, <label>
   - FINDING <n> <title>: "<note>" (<name>), followed by its screenshots, for a finding not passed on the current `sha`; a passed finding goes in the Passed line
   - SKIPPED <label> <step title>: "<note>" (<name>), the step needs rewriting or a decision
   - Accepted risk, not run: <label> <step title>: <its what-is-lost line>, for a developer step the developer skipped with a note
   - Not yet tested: <label>, <label>, including steps skipped without a note
   ```
   `<mode>` is the ticket's `/deliver-tickets` mode from the run's `state.md`; leave it out for a page built outside a run. `k` is the position of the run's current `sha` among the distinct `sha` values in that ticket's events, in order. Quote notes verbatim; take a note's `sha` from the event that last changed its text. Screenshots: fetch each id in `images` from the QA host's blob endpoint, upload it with Linear `prepare_file_upload` and embed the returned markdown under that step's line. Recipes take no mark and are left out.
3. Status, by id, checking `state` in the response (a name silently no-ops): any current fail → the profile's failed status. Every step, developer steps included, passed on the current `sha` → its accepted status; a developer step the developer skipped with a note is accepted risk and counts here. Anything less leaves the status alone; when the only gap is skipped steps, say so to the developer, who rewrites each under a new id or accepts the ticket.
4. Record the sync with the QA host's sync endpoint: the ticket, the newest event's `at`, and the comment ids.
5. Reply with one line per ticket: passed/failed counts, the status move, the comment link. End with the release line: cleared, or the failed before-release steps and how many are left in which tickets, and the tickets not counted because they are not on dev.

The retro's post-QA addendum counts, per ticket, the QA rounds that had a fail (distinct `sha` values with a fail event) and the failed steps from these events.
