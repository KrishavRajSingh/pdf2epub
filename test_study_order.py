"""ftak.net asks /api/study-order whether a study pass was paid for. No network."""
import io
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from unittest import mock

os.environ["LOG_DIR"] = tempfile.mkdtemp()
os.environ["JOB_DIR"] = tempfile.mkdtemp()
import app as pdf2epub

CID = "11111111-2222-3333-4444-555555555555"


def ask(items=None, cid=CID, boom=False, token="t"):
    def polar(req, timeout=0):
        if boom:
            raise OSError("polar down")
        return io.BytesIO(json.dumps({"items": items}).encode())
    with mock.patch.object(pdf2epub, "POLAR_TOKEN", token), mock.patch.object(pdf2epub.urllib.request, "urlopen", polar):
        r = pdf2epub.study_order(cid)
    return r.status_code, json.loads(r.body)


def order(days=0, status="paid", product=pdf2epub.STUDY_PRODUCT):
    made = datetime.now(timezone.utc) - timedelta(days=days)
    return [{"status": status, "product_id": product, "created_at": made.isoformat().replace("+00:00", "Z"),
             "customer": {"email": "reader@example.com"}}]


def main():
    code, d = ask(order())
    assert code == 200 and d["paid"] is True and set(d) == {"paid", "until"}, d  # never who paid
    assert ask(order(days=122))[1]["paid"] is True
    assert ask(order(days=124))[1]["paid"] is False
    assert ask(order(status="refunded"))[1]["paid"] is False
    assert ask(order(product="8cc26711-0827-4d3a-a2ad-d89cc7a2b9e1"))[1]["paid"] is False  # a book pass is not a study pass
    assert ask([])[1] == {"paid": False}
    assert ask(order(), cid="x&limit=100")[1] == {"paid": False}
    assert ask(boom=True)[0] == 503 and ask(order(), token="")[0] == 503  # silence is not "not paid"
    print("ok: study order check")


if __name__ == "__main__":
    main()
