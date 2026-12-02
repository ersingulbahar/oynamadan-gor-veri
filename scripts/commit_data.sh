#!/usr/bin/env bash
# data/ klasöründe değişiklik varsa commit atıp gönderir; yoksa hiçbir şey yapmaz.
set -euo pipefail

git add data
if git diff --cached --quiet; then
  echo "Değişiklik yok."
  exit 0
fi

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "$1"
git pull --rebase
git push
