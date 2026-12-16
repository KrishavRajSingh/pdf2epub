"""Every local module app.py imports is copied into the image.

12-16: book_translate.py was imported by app.py but not in the Dockerfile's COPY line; the deploy built
an app that could not start and epub.ftak.net answered 502 for ~10 minutes.
Run: python3 test_dockerfile.py
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    copied = set()
    for line in (ROOT / "Dockerfile").read_text().splitlines():
        if line.startswith("COPY "):
            copied.update(line.split()[1:-1])
    seen, todo = set(), ["app"]
    while todo:
        mod = todo.pop()
        if mod in seen:
            continue
        seen.add(mod)
        src = (ROOT / f"{mod}.py").read_text()
        for m in re.finditer(r"^\s*(?:import|from)\s+([A-Za-z_]\w*)", src, re.M):
            if (ROOT / f"{m.group(1)}.py").exists():
                todo.append(m.group(1))
    missing = sorted(f"{m}.py" for m in seen if f"{m}.py" not in copied)
    assert not missing, f"imported but not copied into the image: {missing}"
    print("ok test_dockerfile")


if __name__ == "__main__":
    main()
