"""scripts/commit_ingest.sh against a throw-away local remote (no network).

The script must push an ingest commit when ``main`` moved during the run, without
merging generated files and without dropping raw records from either side
(review round 1, A3).
"""

from __future__ import annotations

import gzip
import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "commit_ingest.sh"

pytestmark = pytest.mark.skipif(shutil.which("git") is None or shutil.which("bash") is None,
                                reason="needs git and bash")


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout


def append_gz(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "ab") as fh:
        for ln in lines:
            fh.write((ln + "\n").encode())


def read_gz(path: Path) -> list[str]:
    with gzip.open(path, "rt") as fh:
        return [ln.strip() for ln in fh if ln.strip()]


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf-8")


@pytest.fixture()
def repos(tmp_path: Path) -> tuple[Path, Path, Path]:
    """(bare remote, the runner's clone, another contributor's clone), one commit on main."""
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(remote), str(seed)], check=True, capture_output=True)
    git(seed, "checkout", "-q", "-b", "main")
    append_gz(seed / "data/raw/feed/2026-01-01.jsonl.gz", ["old-1"])
    write(seed / "data/state/seen/feed.json", json.dumps({"old-1": "h"}))
    write(seed / "data/derived/events.txt", "built from: old-1\n")
    write(seed / "site/dist/index.html", "site v1\n")
    write(seed / "src/code.txt", "v1\n")
    git(seed, "add", "-A")
    git(seed, "commit", "-q", "-m", "seed")
    git(seed, "push", "-q", "origin", "main")
    runner, other = tmp_path / "runner", tmp_path / "other"
    for d in (runner, other):
        subprocess.run(["git", "clone", "-q", str(remote), str(d)], check=True, capture_output=True)
        git(d, "config", "user.name", "test")
        git(d, "config", "user.email", "test@example.invalid")
    return remote, runner, other


REBUILD = ("python -c \"import gzip,glob,pathlib;"
           "ls=[l.strip() for p in sorted(glob.glob('data/raw/*/*.gz')) for l in gzip.open(p,'rt') if l.strip()];"
           "pathlib.Path('data/derived/events.txt').write_text('built from: '+' '.join(ls)+chr(10));"
           "pathlib.Path('site/dist/index.html').write_text('site: '+pathlib.Path('src/code.txt').read_text())\"")


def run_script(cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(SCRIPT), "obesity", "origin", "main"], cwd=cwd, text=True,
                          capture_output=True, env={**__import__("os").environ, "REBUILD_CMD": REBUILD})


def ingest(runner: Path) -> None:
    """What a run leaves behind: appended raw records, a new raw file, state and derived files."""
    append_gz(runner / "data/raw/feed/2026-01-01.jsonl.gz", ["new-2"])
    append_gz(runner / "data/raw/feed/2026-01-02.jsonl.gz", ["new-3"])
    write(runner / "data/state/seen/feed.json", json.dumps({"old-1": "h", "new-2": "h", "new-3": "h"}))
    write(runner / "data/derived/events.txt", "built from: old-1 new-2 new-3\n")
    write(runner / "site/dist/index.html", "site v1 with new data\n")


def test_fast_forward_push(repos: tuple[Path, Path, Path]) -> None:
    remote, runner, _ = repos
    ingest(runner)
    res = run_script(runner)
    assert res.returncode == 0, res.stderr
    assert "pushed" in res.stdout
    assert git(runner, "rev-parse", "HEAD") == git(remote, "rev-parse", "main")


def test_no_changes_is_a_clean_exit(repos: tuple[Path, Path, Path]) -> None:
    _, runner, _ = repos
    res = run_script(runner)
    assert res.returncode == 0 and "no data changes" in res.stdout


def test_main_moved_with_conflicting_generated_files(repos: tuple[Path, Path, Path]) -> None:
    remote, runner, other = repos
    ingest(runner)
    # meanwhile somebody pushes code, a rebuilt site, rebuilt derived data AND their own
    # raw record into the same day's file: every one of these would stop a rebase
    write(other / "src/code.txt", "v2\n")
    write(other / "site/dist/index.html", "site v2\n")
    write(other / "data/derived/events.txt", "rebuilt by the other push\n")
    append_gz(other / "data/raw/feed/2026-01-01.jsonl.gz", ["theirs-9"])
    git(other, "add", "-A")
    git(other, "commit", "-q", "-m", "code and data push during the run")
    git(other, "push", "-q", "origin", "main")

    res = run_script(runner)
    assert res.returncode == 0, res.stderr
    assert "main moved during the run" in res.stderr
    assert git(runner, "rev-parse", "HEAD") == git(remote, "rev-parse", "main")
    # the other push is an ancestor: nothing was force-pushed or rewritten
    git(runner, "merge-base", "--is-ancestor", git(other, "rev-parse", "HEAD").strip(), "HEAD")
    # raw records of both sides survive, in one append-only file
    assert read_gz(runner / "data/raw/feed/2026-01-01.jsonl.gz") == ["old-1", "theirs-9", "new-2"]
    assert read_gz(runner / "data/raw/feed/2026-01-02.jsonl.gz") == ["new-3"]
    # generated files were rebuilt from the merged raw data with the pushed code, not merged
    assert (runner / "data/derived/events.txt").read_text() == "built from: old-1 theirs-9 new-2 new-3\n"
    assert (runner / "site/dist/index.html").read_text() == "site: v2\n"
    assert (runner / "src/code.txt").read_text() == "v2\n"
    assert set(json.loads((runner / "data/state/seen/feed.json").read_text())) == {"old-1", "new-2", "new-3"}
