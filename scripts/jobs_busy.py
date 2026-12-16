#!/usr/bin/env python3
"""Print the conversions the RUNNING app is busy with; nothing when a restart is safe.

Run inside the app container (stdin): docker compose exec -T app python3 - < scripts/jobs_busy.py
A queued or running job blocks: a paid one (one-book purchase or pass key) for up to 3 h, a free one for
20 min. ponytail (12-12, K L): the log-only guard (paid_busy.py) read one-book purchases as unpaid and
two deploys killed a 758-page paid scan; the job files are what the app itself is doing.
"""
import json, os, time
from pathlib import Path

PAID_MAX, FREE_MAX = 3 * 3600, 20 * 60


def busy(job_dir: Path, now: float) -> list:
    out = []
    for p in sorted(job_dir.glob("*.json")):
        try:
            s = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if s.get("state") not in ("queued", "running"):
            continue
        age = now - float(s.get("t", 0))
        if age <= (PAID_MAX if s.get("paid") else FREE_MAX):
            out.append(f"{p.stem[:6]}:{'paid' if s.get('paid') else 'free'}:{int(age // 60)}m")
    # (12-16) a book being translated is paid for (or a pass's free book): a restart would lose it
    for p in sorted((job_dir / "book-translate").glob("*.json")):
        try:
            s = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        age = now - float(s.get("started", 0))
        if s.get("status") == "working" and age <= PAID_MAX:
            out.append(f"{p.stem[:6]}:translate:{int(age // 60)}m")
    return out


if __name__ == "__main__":
    for line in busy(Path(os.environ.get("JOB_DIR", "/tmp/pdf2epub-jobs")), time.time()):
        print(line)
