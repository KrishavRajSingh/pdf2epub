"""12-24 (P-wall-repeat): a reader's 4th walled scan showed the same one-book offer as the 1st. From the 2nd
different scan on, the year pass is the big button. Runs the page's own offer functions in node."""
import json
import shutil
import subprocess

import app as A
import i18n

HEAD = """
const store={};const localStorage={getItem:k=>k in store?store[k]:null,setItem:(k,v)=>{store[k]=String(v)}};
const window=globalThis;const evs=[];const ev=(n,d)=>evs.push([n,d&&d.why]);
const V='testvisitor1',BTN='',GHOST='',PN=20,K='';let PHONEUA=false;
function short(n){return n>0&&n<=400}function buy(w){return '/go/onebook?why='+w}function buy3(w){return '/go/short?why='+w}
function laterBox(o){return '[later:'+o+']'}
"""


def _cut(page, start, end):
    i = page.index(start)
    return page[i:page.index(end, i)]


def run(js, code=""):
    page = A._page(code) if code else A._page()
    src = (HEAD + _cut(page, "function wallFiles()", "// 12-10 wall walk")
           + _cut(page, "function seen()", "// 12-23: nothing downloads")
           + _cut(page, "function nobuy()", "// ponytail (12-09, user picked")
           + _cut(page, "const BIG=", "// 12-17 (P-phone-later)")
           + _cut(page, "function refundNote(", "document.addEventListener('click',async(e)=>{"))
    out = subprocess.run(["node", "-e", src + js], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr[-1500:]
    return json.loads(out.stdout)


ON = "window._hol={on:true,price:9};"
WALK = """const o=[];for(const [n,f,p] of [['a.pdf',pitchLayer,300],['a.pdf',pitchLayer,300],['b.pdf',pitchOcr,200],['c.pdf',pitchLayer,500]]){
 window.capName=n;o.push(f(p))}console.log(JSON.stringify({o,evs,walls:store.walls||''}))"""


def test_second_scan_leads_with_the_pass():
    r = run(ON + WALK)
    first, same, second, third = r["o"]
    for x in (first, same):  # wall 1, and the same file again: today's offer
        assert "Get the full book - $1" in x and "why=multi" not in x, x
        assert "or every book for a year - $9" in x and "[later:layer]" in x, x
    assert "That is 2 books" in second and "That is 3 books" in third
    assert second.index("/go/holiday?why=multi&") < second.index("/go/short?why=multi-one"), second
    assert ">Every book for a year - $9<" in second and ">or just this book - $3<" in second
    assert "/go/layer?why=multi-one" in third and ">or just this book - $1<" in third
    for x in (second, third):
        assert x.count("/go/holiday") == 1 and "Get the full book" not in x and "[later:holiday]" in x, x
        assert "Refund if" in x and 'id="nobuy"' in x
    assert r["evs"] == [["multi_wall", "2"], ["multi_wall", "3"]], r["evs"]
    assert ".pdf" not in r["walls"], "file names stay out of storage"


def test_pass_off_or_huge_keeps_the_old_offer():
    for hol in ("", "window._hol={on:false,price:9};"):
        x = run(hol + WALK)["o"][2]
        assert "Get the full book - $3" in x and "why=multi" not in x and "/go/shelf" in x, x
    x = run(ON + "window.capName='a';pitchOcr(300);window.capName='b';console.log(JSON.stringify(pitchOcr(2500)))")
    assert "why=multi" not in x, x


def test_list_ends_after_14_days():
    js = ON + "window.capName='a';pitchLayer(300);const w=JSON.parse(store.walls);w[0].t-=%d*864e5;store.walls=JSON.stringify(w);window.capName='b';console.log(JSON.stringify(pitchLayer(300)))"
    assert "why=multi" in run(js % 13)
    assert "why=multi" not in run(js % 15)
    assert "Get the full book" in run(ON + "store.walls='[\"old\",null]';window.capName='b';console.log(JSON.stringify(pitchLayer(300)))")


def test_every_language():
    for code in i18n.LANGS:
        x = run(ON + WALK, code)["o"][2]
        for s in ("That is", "Every book for", "just this book"):
            assert s not in x, (code, s)
        assert "- US$9<" in x and "- US$3<" in x and "why=multi&" in x, (code, x)


if __name__ == "__main__":
    if not shutil.which("node"):
        raise SystemExit("FAIL: node is needed for this check")
    for t in (test_second_scan_leads_with_the_pass, test_pass_off_or_huge_keeps_the_old_offer,
              test_list_ends_after_14_days, test_every_language):
        t()
    print("ok")
