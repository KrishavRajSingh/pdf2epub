"""Deploy guard, second half: the app's own job files say what is converting.

ponytail (12-12, K L): two deploys killed a paid 758-page scan the log-based guard could not see.
Run: python3 test_jobs_busy.py
"""
import importlib.util, json, os, tempfile, time
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
os.environ["JOB_DIR"] = tempfile.mkdtemp()
spec = importlib.util.spec_from_file_location("jb", Path(__file__).parent / "scripts" / "jobs_busy.py")
jb = importlib.util.module_from_spec(spec); spec.loader.exec_module(jb)


def main():
    d, now = Path(os.environ["JOB_DIR"]), time.time()
    def job(name, **s):
        (d / f"{name}.json").write_text(json.dumps(s))
    job("paidlong0000000000000000", t=now - 55 * 60, state="running", paid=True)   # the K L case: 55 min in
    job("freenew00000000000000000", t=now - 2 * 60, state="queued", paid=False)
    job("freeold00000000000000000", t=now - 40 * 60, state="running", paid=False)  # stuck free job: no block
    job("paiddone0000000000000000", t=now - 60, state="done", paid=True)
    job("paiddead0000000000000000", t=now - 4 * 3600, state="running", paid=True)   # long dead
    got = jb.busy(d, now)
    assert [g.split(":")[0] for g in got] == ["freene", "paidlo"], got
    # (12-16) a book being translated blocks a restart too; a finished one does not
    (d / "book-translate").mkdir(exist_ok=True)
    (d / "book-translate" / "trwork000000000000000000.json").write_text(json.dumps({"status": "working", "started": now - 300}))
    (d / "book-translate" / "trdone000000000000000000.json").write_text(json.dumps({"status": "done", "started": now - 300}))
    assert [g for g in jb.busy(d, now) if "translate" in g] == ["trwork:translate:5m"], jb.busy(d, now)
    # a pass key with no checkout id marks its job paid (owner), and running keeps that mark
    import app as a
    jid = a._job_start(lambda: a.JSONResponse({}), cid="", owner="KEY123")
    assert json.loads((d / f"{jid}.json").read_text())["paid"] is True
    # the restart command asks the app again in the same ssh call as `docker compose up`
    s = (Path(__file__).parent / "scripts" / "deploy-vps.sh").read_text()
    assert "jobs_busy.py" in s and s.index("$guard") < s.index("docker compose up -d"), "guard missing"
    print("ok jobs_busy")


if __name__ == "__main__":
    main()
