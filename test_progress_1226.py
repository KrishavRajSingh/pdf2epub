"""12-26 (a buyer restarted a running book, its clock looked stuck): the page is told how much is done, and the
clock moves by itself while a status request hangs."""
import json
import os
import re
import shutil
import subprocess
import tempfile

os.environ["JOB_DIR"], os.environ["LOG_DIR"] = tempfile.mkdtemp(), tempfile.mkdtemp()
import pymupdf  # noqa: E402

import app  # noqa: E402

src = pymupdf.open()
for k in range(120):
    src.new_page().insert_text((72, 90), f"Page number {k} has a few plain words on it for the reader.")
seen, write = [], app._job_write
app._job_write = lambda jid, **s: (seen.append(s), write(jid, **s))
app._JOB_NOW.jid, app._JOB_NOW.paid, app._JOB_NOW.note = "x" * 24, True, {}
app._job_note(scan="layer:120")
app.layer_scan_pages(src, "en", drive=lambda img, lang: "words", pics=app.layer_pics(src))
pct = [s["pct"] for s in seen if "pct" in s]
assert pct == sorted(set(pct)) and pct[0] <= 3 and 90 <= pct[-1] < 100, pct
assert max(b - a for a, b in zip(pct, pct[1:])) <= 8, pct  # no long silence
assert all(s["scan"] == "layer:120" and s["paid"] for s in seen)  # the first note is still there
assert json.loads((app.JOB_DIR / ("x" * 24 + ".json")).read_text())["pct"] == pct[-1]
app._JOB_NOW.jid = ""

js = next(v for v in vars(app).values() if isinstance(v, str) and "async function pollJob(j,tick)" in v)
part = js[js.index("async function pollJob(j,tick)"):js.index("// ponytail: any failure ends with")]
clock = re.search(r"let PCT=0;function clock.*", js).group(0)
node = shutil.which("node")
if node:
    out = subprocess.run([node, "-e", """
const localStorage={removeItem(){}},window={},location={pathname:'/onebook'};let n=0,cut=0;
globalThis.fetch=(u,o)=>{n++;
 if(n===2)return new Promise((ok,no)=>o.signal.addEventListener('abort',()=>{cut++;no(new Error('abort'))}));  // hangs
 return Promise.resolve({status:200,json:async()=>n===1?{state:'running',pct:34}:{state:'done'}})};
""" + clock + part + """
const told=[];pollJob('j',k=>told.push(clock(k))).then(u=>{console.log(JSON.stringify([u,cut,told]))});
"""], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[-600:]
    url, cut, told = json.loads(out.stdout)
    assert url == "/job/j/epub" and cut == 1, out.stdout
    assert len(set(told)) >= 14 and all(t.endswith(", 34%") for t in told), told
print("ok: progress")
