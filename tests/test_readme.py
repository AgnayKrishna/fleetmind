"""The links and pictures in README.md, DEPLOY.md, DEMO.md and the guides lead somewhere."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = [ROOT / "README.md", ROOT / "DEPLOY.md", ROOT / "DEMO.md", *sorted((ROOT / "guides").glob("*.md"))]


def _text(page):
    """Without code: it can have brackets that aren't links."""
    return re.sub(r"(?s)```.*?```|`[^`\n]*`", "", page.read_text(encoding="utf-8"))


def _anchors(page):
    """The names GitHub gives the headings."""
    heads = re.findall(r"(?m)^#{1,6} (.+)$", re.sub(r"(?s)```.*?```", "", page.read_text(encoding="utf-8")))
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in heads}


def test_every_link_and_picture_exists():
    missing, seen = [], 0
    for page in PAGES:
        text = _text(page)
        for link in re.findall(r"\]\(([^)\s]+)\)", text) + re.findall(r'(?:src|srcset|href)="([^"]+)"', text):
            if re.match(r"[a-z]+:", link):
                continue
            seen += 1
            path, _, anchor = link.partition("#")
            target = page.parent / path if path else page
            if not target.exists() or anchor and anchor not in _anchors(target):
                missing.append(f"{page.name}: {link}")
    assert seen > 30 and not missing, missing


def test_every_picture_in_the_readme_is_small_and_has_a_description():
    images = re.findall(r"<img [^>]*>", _text(ROOT / "README.md"))
    assert images and all(re.search(r'alt="[^"]{5,}"', i) for i in images), images
    big = [p.name for p in (ROOT / ".github" / "readme").iterdir() if p.stat().st_size > 300_000]
    assert not big, big
