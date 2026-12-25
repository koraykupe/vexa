"""clean-bots against a stub `docker`: it removes only finished bots whose tape upload is proven."""
from __future__ import annotations

import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "bin" / "clean-bots"

UPLOADED = '{"event":"capture_signal.tape_uploaded","part":"captured-signal","bytes":9}'
BOTLOG = '{"event":"capture_signal.tape_uploaded","part":"botlog","bytes":9}'
FAILED = '{"event":"capture_signal.tape_upload_failed","part":"stt","error":"x"}'
TOO_BIG = '{"event":"capture_signal.tape_upload_skipped","part":"captured-signal","bytes":9}'

STUB = """#!/usr/bin/env bash
case "$1" in
  ps) echo "$@" >> "$STUB_DIR/calls"; ls "$STUB_DIR/c" ;;
  inspect) cat "$STUB_DIR/c/$4/info" ;;
  logs) cat "$STUB_DIR/c/$2/log" ;;
  rm) shift; echo "rm $*" >> "$STUB_DIR/calls" ;;
esac
"""


def _run(tmp_path, bots, *, pct=50, **env):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in {"docker": STUB, "df": f"#!/bin/sh\necho Use%\necho ' {pct}%'\n"}.items():
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    for cid, (hours, log) in bots.items():
        d = tmp_path / "c" / cid
        d.mkdir(parents=True)
        ended = datetime.now(timezone.utc) - timedelta(hours=hours)
        (d / "info").write_text(f"/vexa-mtg-{cid} {ended.strftime('%Y-%m-%dT%H:%M:%S.123456789Z')}\n")
        (d / "log").write_text("\n".join(log) + "\n")
    out = subprocess.run(
        ["bash", str(SCRIPT)], capture_output=True, text=True, check=True,
        env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "STUB_DIR": str(tmp_path), **env},
    ).stdout
    calls = (tmp_path / "calls").read_text().splitlines()
    assert "status=exited" in calls[0]
    return [c for c in calls if c.startswith("rm")], out


def test_only_old_bots_with_a_proven_upload_go(tmp_path):
    removed, out = _run(tmp_path, {
        "1-ok": (30, [UPLOADED, BOTLOG]),
        "2-young": (5, [UPLOADED]),
        "3-failed": (30, [UPLOADED, FAILED]),
        "4-toobig": (30, [TOO_BIG, BOTLOG]),
        "5-silent": (30, ["crashed"]),
    })
    assert removed == ["rm 1-ok"]  # no -f, no -v
    assert "vexa-mtg-3-failed vexa-mtg-4-toobig vexa-mtg-5-silent" in out


def test_a_full_disk_shortens_the_wait(tmp_path):
    removed, _ = _run(tmp_path, {"2-young": (5, [UPLOADED]), "6-justnow": (1, [UPLOADED])}, pct=90)
    assert removed == ["rm 2-young"]


def test_dry_run_removes_nothing(tmp_path):
    removed, out = _run(tmp_path, {"1-ok": (30, [UPLOADED])}, DRY_RUN="1")
    assert removed == []
    assert "would remove vexa-mtg-1-ok" in out
