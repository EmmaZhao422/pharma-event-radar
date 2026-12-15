#!/usr/bin/env bash
# Commit the result of an ingest run and push it to main, also when main moved while
# the run was in flight (review round 1, A3; round 2, H5).
#
# Why not `git pull --rebase`: the run rewrites generated files (data/derived, site/dist,
# gzip members under data/raw). If anyone pushes one of those while the run is fetching,
# a rebase stops on a binary conflict and the whole run -- including its new raw
# records -- is lost. Generated files must never be merged; they are rebuilt.
#
# What this does instead, when origin/main is not an ancestor of HEAD:
#   1. set aside the files only an ingest run creates: raw records it appended and the
#      seen-indexes / source health under data/state;
#   2. reset the working tree to origin/main (so pushed code and data win everywhere else);
#   3. put the new raw records back -- a raw file that exists on both sides is NOT
#      overwritten: its records of this run are appended as a new gzip member, so nothing
#      that main holds is dropped -- and restore data/state;
#   4. rebuild every derived file and the site from the merged raw data with
#      RADAR_NO_NETWORK=1 (no source is contacted again) and commit that.
# It retries up to three times, then fails loudly; a failed push never leaves a
# half-merged tree behind because nothing is merged.
#
# Usage: scripts/commit_ingest.sh [market] [remote] [branch]
#   REBUILD_CMD overrides the rebuild command (used by tests/test_commit_ingest.py).
set -euo pipefail

MARKET="${1:-obesity}"
REMOTE="${2:-origin}"
BRANCH="${3:-main}"
REBUILD_CMD="${REBUILD_CMD:-python -m event_radar run-all --market $MARKET --from-stage normalize}"
MSG="${COMMIT_MSG:-data: ingest} $(date -u +%Y-%m-%dT%H:%MZ)"

commit_if_changed() {
  git add data site/dist
  if git diff --cached --quiet; then
    return 1
  fi
  git commit -q -m "$MSG"
}

if ! commit_if_changed; then
  echo "no data changes"
  exit 0
fi

for attempt in 1 2 3; do
  git fetch -q "$REMOTE" "$BRANCH"
  if git merge-base --is-ancestor FETCH_HEAD HEAD; then
    if git push -q "$REMOTE" "HEAD:$BRANCH"; then
      echo "pushed $(git rev-parse --short HEAD) (attempt $attempt)"
      exit 0
    fi
    echo "push rejected (attempt $attempt); main moved again" >&2
    continue
  fi

  echo "main moved during the run (attempt $attempt): rebuilding on top of $(git rev-parse --short FETCH_HEAD)" >&2
  base="$(git merge-base FETCH_HEAD HEAD)"
  keep="$(mktemp -d)"
  # raw files this run added or appended to, relative to the commit it started from
  git diff --name-only --diff-filter=AM "$base" HEAD -- data/raw > "$keep/raw.list"
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    mkdir -p "$keep/new/$(dirname "$f")"
    cp "$f" "$keep/new/$f"
    if git cat-file -e "$base:$f" 2>/dev/null; then
      git show "$base:$f" > "$keep/base.bin"
      # append-only file: the bytes after the base version are this run's gzip member(s)
      tail -c "+$(( $(wc -c < "$keep/base.bin") + 1 ))" "$f" > "$keep/new/$f.delta"
    fi
  done < "$keep/raw.list"
  mkdir -p "$keep/state"
  [ -d data/state ] && cp -r data/state/. "$keep/state/"

  git reset -q --hard FETCH_HEAD

  while IFS= read -r f; do
    [ -n "$f" ] || continue
    mkdir -p "$(dirname "$f")"
    if [ ! -e "$f" ]; then
      cp "$keep/new/$f" "$f"                    # new on our side only
    elif [ -e "$keep/new/$f.delta" ]; then
      cat "$keep/new/$f.delta" >> "$f"          # both sides have it: append our members
    elif ! cmp -s "$keep/new/$f" "$f"; then
      cat "$keep/new/$f" >> "$f"                # created independently on both sides
    fi
  done < "$keep/raw.list"
  # Seen-indexes and source health describe this run's fetches. Keys that main added in
  # the meantime are re-derived: a record already stored is recognised by its hash.
  python - "$keep/state" <<'PY'
import json, pathlib, shutil, sys
ours = pathlib.Path(sys.argv[1])
theirs = pathlib.Path("data/state")
for src in ours.rglob("*"):
    if not src.is_file():
        continue
    dst = theirs / src.relative_to(ours)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and src.parent.name == "seen":
        merged = json.loads(dst.read_text("utf-8"))
        merged.update(json.loads(src.read_text("utf-8")))
        dst.write_text(json.dumps(merged, ensure_ascii=False, sort_keys=True, indent=1) + "\n", "utf-8")
    else:
        shutil.copyfile(src, dst)
PY
  rm -rf "$keep"

  RADAR_NO_NETWORK=1 bash -c "$REBUILD_CMD"
  if ! commit_if_changed; then
    echo "nothing left to commit after rebuilding on main"
    exit 0
  fi
done

echo "could not push after 3 attempts; the run's raw records are in this job's workspace only" >&2
exit 1
