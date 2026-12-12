"""
scripts/site_text.py

The texts of the public site that are translated: every visible piece of text
of its pages, the title, the description and the attributes read aloud or
shown (alt, aria-label, placeholder, title). The site's script translates the
same pieces in the browser (site/i18n.js); the tests check that each one has
its French, Arabic and Spanish version.

    python scripts/site_text.py          # the texts without a translation, by language
"""

import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
PAGES = ["index.html", "guide.html", "about.html", "contact.html", "privacy.html", "404.html"]
LANGUAGES = ["fr", "ar", "es"]
ATTRIBUTES = ("alt", "aria-label", "placeholder", "title")
# Inside these, nothing is translated (code, the brand, numbers that read the same everywhere)
SKIPPED = {"script", "style", "code", "kbd"}
NO_LETTER = re.compile(r"^[^A-Za-z]*$")


def normal(text: str) -> str:
    """Spaces as the browser shows them: runs of white space are one space, none at the ends."""
    return re.sub(r"\s+", " ", text).strip()


class Texts(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found: list[str] = []
        self._skip = 0
        self._keep = []          # elements marked translate="no", by depth
        self._depth = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        void = tag in ("img", "input", "meta", "link", "br", "hr", "source", "path", "circle", "rect", "line")
        if not void:
            self._depth += 1
            if a.get("translate") == "no":
                self._keep.append(self._depth)
            if tag in SKIPPED:
                self._skip += 1
        self._in_title = tag == "title"
        if self._keep:
            return
        if tag == "meta" and a.get("name") == "description":
            self._add(a.get("content"))
        for name in ATTRIBUTES:
            self._add(a.get(name))

    def handle_startendtag(self, tag, attrs):
        a = dict(attrs)
        if self._keep:
            return
        for name in ATTRIBUTES:
            self._add(a.get(name))

    def handle_endtag(self, tag):
        if tag in ("img", "input", "meta", "link", "br", "hr", "source", "path", "circle", "rect", "line"):
            return
        if self._keep and self._keep[-1] == self._depth:
            self._keep.pop()
        if tag in SKIPPED and self._skip:
            self._skip -= 1
        self._depth -= 1
        self._in_title = False

    def handle_data(self, data):
        if self._skip or self._keep:
            return
        self._add(data)

    def _add(self, text):
        if not text:
            return
        text = normal(text)
        if text and not NO_LETTER.match(text) and text not in self.found:
            self.found.append(text)


def page_texts(html: str) -> list[str]:
    parser = Texts()
    parser.feed(html)
    return parser.found


def script_texts() -> list[str]:
    """The texts written by site.js (quiz, demo, form): passed through t("…") there."""
    source = (SITE / "site.js").read_text(encoding="utf-8")
    return [json.loads(f'"{m}"') for m in re.findall(r'\bt\("((?:[^"\\]|\\.)*)"\)', source)]


def all_texts() -> list[str]:
    texts: list[str] = []
    for name in PAGES:
        for text in page_texts((SITE / name).read_text(encoding="utf-8")) + []:
            if text not in texts:
                texts.append(text)
    for text in script_texts():
        if text not in texts:
            texts.append(text)
    return texts


def translations() -> dict[str, dict[str, str]]:
    """site/i18n.js: one JSON object after its first '=' (the file is also read by the browser)."""
    source = (SITE / "i18n.js").read_text(encoding="utf-8")
    start, end = source.index("{"), source.rindex("}")
    return json.loads(source[start:end + 1])


def main() -> int:
    texts = all_texts()
    table = translations() if (SITE / "i18n.js").exists() else {}
    missing = {lang: [t for t in texts if t not in table.get(lang, {})] for lang in LANGUAGES}
    print(json.dumps(missing, ensure_ascii=False, indent=1))
    return 0 if not any(missing.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
