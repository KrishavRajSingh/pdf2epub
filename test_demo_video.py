"""Homepage demo video (12-24): served with Range (iPhone Safari needs it), captioned in every language, its event is counted."""
import os
import tempfile
os.environ.setdefault("LOG_DIR", tempfile.mkdtemp())
from fastapi.testclient import TestClient  # noqa: E402
import app  # noqa: E402

c = TestClient(app.app)
r = c.get("/demo.mp4", headers={"Range": "bytes=0-1"})
assert r.status_code == 206 and len(r.content) == 2 and r.headers["content-type"] == "video/mp4", r.status_code
assert c.get("/demo.jpg").headers["content-type"] == "image/jpeg"
for lang in app.DEMO_TXT:
    h = app._page(lang)
    assert 'src="/demo.mp4"' in h and "__DEMO" not in h, lang
    assert app.html.escape(app.DEMO_TXT[lang][0]) in h, lang
assert set(app.LANGS) | {"en"} == set(app.DEMO_TXT)
assert "hero_video_play" in app.BEACONS
print("ok demo video")
