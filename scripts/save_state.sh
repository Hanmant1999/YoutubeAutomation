#!/usr/bin/env bash
# Commit the channel memory (state/) back to the repo from GitHub Actions. Retries if another workflow
# pushed in the meantime; each workflow writes its own files in state/, so the rebase never conflicts.
set -euo pipefail
# Extra paths after the message are committed too (the weekly review updates config/skills/5-channel-evidence.md).
msg="${1:-Update channel memory}"
shift || true
[ -d state ] || exit 0
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add state/ "$@"
if git diff --cached --quiet; then echo "state/ unchanged"; exit 0; fi
git commit -q -m "$msg [skip ci]"
for i in 1 2 3 4 5; do
  if git pull -q --rebase && git push -q; then echo "state/ saved"; exit 0; fi
  echo "push failed, retry $i"; sleep $((i * 5))
done
echo "::error::Could not save state/ to the repo"; exit 1
