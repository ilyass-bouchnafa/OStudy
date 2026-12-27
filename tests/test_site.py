"""The public site (site/, built by scripts/build_site.py): links, claims and accessibility basics."""
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build_site  # noqa: E402
import site_text  # noqa: E402

PAGES = ["index.html", "guide.html", "about.html", "contact.html", "privacy.html", "404.html"]

# Said in the mockups, false or unmeasured (docs/design/maquettes/VERIFICATION.md): never on the site
FORBIDDEN = [
    "plain words", "invented citations", "and more", "right to left", "no setup",
    "after every change", "each change is tested", "every sentence points",
    "saved and will be sent", "resets in",
]


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.images, self.ids, self.text = [], [], set(), []
        self.title = self.description = self.lang = None
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        if tag == "html":
            self.lang = a.get("lang")
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        if tag in ("link", "script") and (a.get("href") or a.get("src")):
            self.links.append(a.get("href") or a.get("src"))
        if tag == "img":
            self.images.append(a)
        if tag == "meta" and a.get("name") == "description":
            self.description = a.get("content")
        self._in_title = tag == "title"

    def handle_endtag(self, tag):
        self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title = data
        self.text.append(data)


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    out = build_site.build(tmp_path_factory.mktemp("site") / "site")
    pages = {}
    for name in PAGES:
        parser = Page()
        parser.feed((out / name).read_text(encoding="utf-8"))
        pages[name] = parser
    return out, pages


def test_every_local_link_and_anchor_exists(site):
    out, pages = site
    for name, page in pages.items():
        for href in page.links:
            if href.startswith(("http", "mailto:", "data:")) or href == "#":
                continue
            path, _, anchor = href.partition("#")
            target = path or name
            assert (out / target).exists(), f"{name}: {href}"
            if anchor and target in pages:
                assert anchor in pages[target].ids, f"{name}: #{anchor} not in {target}"


def test_no_claim_the_code_does_not_back(site):
    _, pages = site
    for name, page in pages.items():
        text = " ".join(page.text).lower()
        for phrase in FORBIDDEN:
            assert phrase not in text, f"{name} says '{phrase}'"


def test_each_page_has_a_language_a_title_a_description_and_image_texts(site):
    _, pages = site
    for name, page in pages.items():
        assert page.lang == "en" and page.title and page.description, name
        for image in page.images:
            assert "alt" in image, f"{name}: {image.get('src')} has no alt"


def test_colours_come_from_the_tokens(site):
    out, _ = site
    for name in PAGES + ["site.js"]:
        source = (out / name).read_text(encoding="utf-8")
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", re.sub(r'href="[^"]*"', "", source)), name


def test_the_404_page_follows_the_path_the_site_is_served_under(tmp_path):
    out = build_site.build(tmp_path / "site", base="/ostudy/")
    assert '<base href="/ostudy/">' in (out / "404.html").read_text(encoding="utf-8")
    assert (out / ".nojekyll").exists() and (out / "assets" / "tokens.css").exists()
    with pytest.raises(ValueError):
        build_site.build(tmp_path / "other", base="ostudy")


def test_contact_details_not_given_yet_are_empty_and_shown_with_their_placeholder():
    script = (Path(build_site.SITE) / "site.js").read_text(encoding="utf-8")
    config = re.search(r"const SITE = \{(.*?)\};", script, re.DOTALL).group(1)
    values = dict(re.findall(r'(\w+): "([^"]*)"', config))
    assert set(values) == {"email", "linkedin", "repo", "photo", "x", "facebook", "instagram", "app"}
    assert values["email"].count("@") == 1
    assert values["linkedin"].startswith("https://www.linkedin.com/in/")
    assert values["repo"].startswith("https://github.com/")
    assert all(values[key] == "" for key in ("photo", "x", "facebook", "instagram", "app"))
    contact = (Path(build_site.SITE) / "contact.html").read_text(encoding="utf-8")
    assert ">[YOUR EMAIL]</a>" in contact and 'id="form-missing"' in contact
    assert '<button class="zel-btn" type="submit">' in contact          # the form stays, as in the mockup
    about = (Path(build_site.SITE) / "about.html").read_text(encoding="utf-8")
    assert 'data-site-placeholder="photo"' in about and ">Your photo</div>" in about


def test_every_image_and_pattern_is_there(site):
    """The pictures of the pages and the tiles and pictures of site.css, all copied by the build."""
    out, pages = site
    for name, page in pages.items():
        for image in page.images:
            if not image["src"].startswith("data:"):          # the founder's photo, empty until given
                assert (out / image["src"]).exists(), f"{name}: {image['src']}"
    css = (out / "site.css").read_text(encoding="utf-8")
    urls = re.findall(r'url\("([^"]+)"\)', css)
    assert {"assets/patterns/zellige-sombre.svg", "assets/patterns/zellige-clair.svg"} <= set(urls)
    for url in urls:
        assert (out / url).exists(), url
    for copied in ("assets/brand/ostudy-logo-blanc.svg", "assets/brand/ostudy-logo-large-blanc.svg",
                   "assets/ostudy-bureau.webp", "assets/demo-cursor.svg"):
        assert (out / copied).exists(), copied


def test_sign_in_shows_only_in_the_copy_the_app_serves(site, tmp_path):
    """Hosted on its own, the site has no account to open: its "Sign in" stays hidden."""
    out, pages = site
    home = (out / "index.html").read_text(encoding="utf-8")
    links = re.findall(r"<a [^>]*>Sign in</a>", home)
    assert links and all('data-app="#signin"' in a and " hidden" in a for a in links)
    assert 'app: "",' in (out / "site.js").read_text(encoding="utf-8")

    in_app = build_site.build(tmp_path / "in-app", "/site/", app=build_site.APP_LINK)
    assert 'app: "../",' in (in_app / "site.js").read_text(encoding="utf-8")
    assert '<meta name="ostudy-site"' in (in_app / "index.html").read_text(encoding="utf-8")


def test_the_demo_is_a_described_picture_for_screen_readers(site):
    out, _ = site
    home = (out / "index.html").read_text(encoding="utf-8")
    window = re.search(r'<div class="demo-win[^>]*>', home).group(0)
    assert 'role="img"' in window and 'aria-label="' in window
    assert '<div aria-hidden="true">' in home.split(window, 1)[1][:40]
    assert re.search(r'<div class="desk[^>]*aria-hidden="true"', home)


def test_the_footer_of_the_mockup_is_on_every_page_and_each_missing_link_is_listed(site):
    """Platform, Resources, Company, the social links and the legal bar stay, as in the mockup.
    A link with no page yet points to "#" and says what it waits for (data-todo or data-site)."""
    out, _ = site
    for name in ("index.html", "guide.html", "about.html", "contact.html", "privacy.html"):
        page = (out / name).read_text(encoding="utf-8")
        footer = page[page.index('<footer class="site-footer zel">'):page.index("</footer>")]
        for title in ("Platform", "Resources", "Company"):
            assert f'<p class="footer-title">{title}</p>' in footer, (name, title)
        for label in ("Facebook", "X (Twitter)", "LinkedIn", "Instagram", "Language"):
            assert f'aria-label="{label}"' in footer, (name, label)
        for text in ("Privacy Policy", "Terms of Service", "Cookie Settings", "All rights reserved."):
            assert text in footer, (name, text)
        for link in re.findall(r'<a [^>]*href="#"[^>]*>', footer):
            assert "data-todo=" in link or "data-site=" in link, (name, link)


# ─── Languages ───────────────────────────────────────────

def test_every_text_of_the_site_is_translated_in_french_arabic_and_spanish():
    texts = site_text.all_texts()
    table = site_text.translations()
    assert set(table) == set(site_text.LANGUAGES)
    for lang in site_text.LANGUAGES:
        missing = [t for t in texts if t not in table[lang]]
        assert not missing, (lang, missing[:5])
        stale = [t for t in table[lang] if t not in texts]
        assert not stale, (lang, stale[:5])


def test_the_demo_answer_keeps_its_bold_words_and_citations_in_every_language():
    key = next(t for t in site_text.all_texts() if t.startswith("A {process}"))
    for lang, table in site_text.translations().items():
        marks = re.findall(r"\{([^}]+)\}", table[key])
        assert [m for m in marks if m.isdigit()] == ["1", "2"] and len(marks) == 4, lang


def test_each_page_loads_its_translations_before_its_script_and_offers_the_four_languages(site):
    out, _ = site
    for name in PAGES:
        page = (out / name).read_text(encoding="utf-8")
        assert '<script src="i18n.js"></script>\n<script src="site.js"></script>' in page, name
        assert "Noto+Sans+Arabic" in page, name
    script = (out / "site.js").read_text(encoding="utf-8")
    assert all(f'code: "{c}"' in script for c in ("en", "fr", "ar", "es"))
    assert 'const LANG_KEY = "ostudy-lang";' in script       # the same choice as the app


def test_the_privacy_page_says_what_leaves_the_computer(site):
    _, pages = site
    text = " ".join(pages["privacy.html"].text)
    for said in ("AI provider", "Ollama", "no cookie", "encrypted", "Google"):
        assert said in text, said
