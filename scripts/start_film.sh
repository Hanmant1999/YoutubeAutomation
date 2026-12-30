#!/usr/bin/env bash
# Starts the weekly film once per week. Called at the end of every Daily Shorts run: the first one after Wednesday 08:00 UTC
# (Gemini's daily limit starts anew then) starts it, normally the Wednesday evening one; a later run makes up for a missed one.
# A film that failed is started once more. SINCE can be set for tests.
set -euo pipefail
if [ -z "${SINCE:-}" ]; then
  days=$(( ($(date -u +%u) + 4) % 7 ))                                   # days since Wednesday
  SINCE=$(date -u -d "$days days ago" +%Y-%m-%dT08:00:00Z)
  if [[ "$SINCE" > "$(date -u +%Y-%m-%dT%H:%M:%SZ)" ]]; then SINCE=$(date -u -d "$((days + 7)) days ago" +%Y-%m-%dT08:00:00Z); fi
fi
runs=$(gh run list --repo "$GITHUB_REPOSITORY" --workflow film-weekly.yml --limit 30 --json createdAt,status,conclusion \
         --jq "[.[] | select(.createdAt >= \"$SINCE\")]")
all=$(jq length <<< "$runs")
good=$(jq '[.[] | select(.status != "completed" or .conclusion == "success")] | length' <<< "$runs")
echo "film runs since $SINCE: $all, of them finished or running: $good"
if [ "$good" -gt 0 ] || [ "$all" -ge 2 ]; then echo "nothing to start"; exit 0; fi
gh workflow run film-weekly.yml --repo "$GITHUB_REPOSITORY" --ref main
echo "::notice::Weekly film started"
