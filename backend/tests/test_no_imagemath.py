"""CI's dependency audit ignores GHSA-rr9w-vmjp-9cg9 (Pillow ImageMath integer division can crash the process; no
fixed Pillow release exists yet). That is only safe while the app never evaluates ImageMath expressions, so this test
fails the moment app or script code starts using it. Remove the test together with the ignore in
.github/workflows/ci.yml once a fixed Pillow is pinned."""

import pathlib
import re

BACKEND = pathlib.Path(__file__).resolve().parent.parent
_IMAGEMATH = re.compile(r"\bImageMath\b")


def test_app_never_uses_pillow_imagemath():
    offenders = []
    for folder in ("app", "scripts"):
        root = BACKEND / folder
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8", errors="ignore")
            if _IMAGEMATH.search(text):
                offenders.append(str(path.relative_to(BACKEND)))
    assert not offenders, (
        "Pillow ImageMath is affected by GHSA-rr9w-vmjp-9cg9 and CI's audit ignores that advisory on the basis that "
        f"the app never uses it. Remove the use, or upgrade Pillow to a fixed release first: {offenders}")
