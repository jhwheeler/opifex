#!/usr/bin/env bash
# Read-only hand-off check for one or more PRs. Prints four counts per PR:
#   silent    review threads resolved with no reply, only the reviewer's comments (with each severity)
#   tier      1 when the draft state contradicts the body's calls, else 0
#   leftovers template leftovers: a second description heading, or a [TODO]
#   mixed     migration files in a PR that also changes app code
# Usage: handoff-check.sh -R owner/repo [options] <PR>...
#   --migrations <ERE>  migration file paths (default: /migrations/[^/]+\.sql$)
#   --app <ERE>         app code paths (default: none, so mixed is not checked)
#   --allow <ERE>       paths that may ride a migration PR (generated schema files)
#   --description <ERE> description heading (default: ^#+ Description)
#   --call <ERE>        a call's line in the body (default: \*\*C[0-9]+\.)
#   --decided <ERE>     a decided call (default: Decided)
#   --built <ERE>       a call whose default is already built (default: default, built)
#   --severity <ERE>    sed -E capture of a finding's severity from its first comment
set -euo pipefail

repo="" migrations='/migrations/[^/]+\.sql$' app="" allow='^$'
description='^#+ Description' call='\*\*C[0-9]+\.' decided='Decided' built='default, built'
severity='^\*\*\[[^]]*\]\*\* *([A-Za-z-]+).*'
prs=()
while (($#)); do
  case "$1" in
    -R) repo="$2"; shift 2 ;;
    --migrations) migrations="$2"; shift 2 ;;
    --app) app="$2"; shift 2 ;;
    --allow) allow="$2"; shift 2 ;;
    --description) description="$2"; shift 2 ;;
    --call) call="$2"; shift 2 ;;
    --decided) decided="$2"; shift 2 ;;
    --built) built="$2"; shift 2 ;;
    --severity) severity="$2"; shift 2 ;;
    -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
    *) prs+=("$1"); shift ;;
  esac
done
[[ -n "$repo" && ${#prs[@]} -gt 0 ]] || { echo "usage: $0 -R owner/repo [options] <PR>..." >&2; exit 2; }
owner="${repo%%/*}" name="${repo#*/}"

query='query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){
  isDraft body
  files(first:100){nodes{path}}
  reviewThreads(first:100){nodes{isResolved path line comments(first:50){nodes{author{login} body}}}}}}}'

for n in "${prs[@]}"; do
  pr=$(gh api graphql -f query="$query" -f o="$owner" -f r="$name" -F n="$n" --jq .data.repository.pullRequest)
  body=$(jq -r .body <<<"$pr")
  draft=$(jq -r .isDraft <<<"$pr")

  silent_lines=$(jq -r '.reviewThreads.nodes[]
    | select(.isResolved and ([.comments.nodes[].author.login] | unique | length) == 1)
    | "\(.path):\(.line // "-")\t\(.comments.nodes[0].body | split("\n")[0])"' <<<"$pr")
  silent=0
  [[ -n "$silent_lines" ]] && silent=$(wc -l <<<"$silent_lines")

  calls=$(grep -cE "$call" <<<"$body" || true)
  done_calls=$(grep -E "$call" <<<"$body" | grep -cE "$decided" || true)
  built_calls=$(grep -E "$call" <<<"$body" | grep -E -v "$decided" | grep -cE "$built" || true)
  open_calls=$((calls - done_calls))
  if ((open_calls == 0)); then body_tier="ready"
  elif ((built_calls == open_calls)); then body_tier="calls with built defaults"
  else body_tier="calls first"; fi
  tier=0
  if [[ "$draft" == true && "$body_tier" != "calls first" ]] || [[ "$draft" == false && "$body_tier" == "calls first" ]]; then tier=1; fi

  descs=$(grep -cE "$description" <<<"$body" || true)
  todos=$(grep -o '\[TODO\]' <<<"$body" | wc -l || true)
  leftovers=$(( (descs > 1 ? descs - 1 : 0) + todos ))

  files=$(jq -r '.files.nodes[].path' <<<"$pr")
  mig_files=$(grep -E "$migrations" <<<"$files" || true)
  mixed=0
  app_files=""
  [[ -n "$app" ]] && app_files=$(grep -E "$app" <<<"$files" | grep -vE "$allow" || true)
  if [[ -n "$mig_files" && -n "$app_files" ]]; then mixed=$(wc -l <<<"$mig_files"); fi

  printf '#%s silent=%s tier=%s leftovers=%s mixed=%s\n' "$n" "$silent" "$tier" "$leftovers" "$mixed"
  if [[ -n "$silent_lines" ]]; then
    while IFS=$'\t' read -r where first; do
      sev=$(sed -nE "s/$severity/\1/p" <<<"$first")
      printf '  silent thread %s (%s)\n' "$where" "${sev:-unknown}"
    done <<<"$silent_lines"
  fi
  printf '  draft=%s, body: %s (%s calls, %s decided, %s open with built defaults)\n' \
    "$draft" "$body_tier" "$calls" "$done_calls" "$built_calls"
  if ((leftovers)); then printf '  description headings=%s, [TODO]=%s\n' "$descs" "$todos"; fi
  if ((mixed)); then sed 's/^/  migration beside app code: /' <<<"$mig_files"; fi
done
