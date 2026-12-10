"""
scripts/build_site.py

Builds the public site (site/) into build/site/, ready to be served as static
files (GitHub Pages or any web server). The design tokens, the component styles
and the logos are copied from the app, so the site and the app never drift.

    python scripts/build_site.py                  # served at the root of a domain
    python scripts/build_site.py --base /ostudy/  # served under a path (GitHub Pages of a project)
    python -m http.server -d build/site 8090      # preview on http://localhost:8090

Each build also writes the copy the app serves as its home page (frontend/public/site/,
ignored by git): there, "Sign in" and "Get started" lead to the app's sign-in page.
"""

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
OUT = ROOT / "build" / "site"
STYLES = ROOT / "frontend" / "src" / "styles"
PUBLIC = ROOT / "frontend" / "public"

FROM_APP = {
    STYLES / "tokens.css": "assets/tokens.css",
    STYLES / "ostudy-components.css": "assets/ostudy-components.css",
    PUBLIC / "brand" / "ostudy-logo.svg": "assets/brand/ostudy-logo.svg",
    PUBLIC / "brand" / "ostudy-logo-large.svg": "assets/brand/ostudy-logo-large.svg",
    PUBLIC / "brand" / "ostudy-icone.svg": "assets/brand/ostudy-icone.svg",
    PUBLIC / "brand" / "ostudy-logo-blanc.svg": "assets/brand/ostudy-logo-blanc.svg",
    PUBLIC / "brand" / "ostudy-logo-large-blanc.svg": "assets/brand/ostudy-logo-large-blanc.svg",
    PUBLIC / "patterns" / "zellige-sombre.svg": "assets/patterns/zellige-sombre.svg",
    PUBLIC / "patterns" / "zellige-clair.svg": "assets/patterns/zellige-clair.svg",
    PUBLIC / "favicon.svg": "favicon.svg",
}


IN_APP = PUBLIC / "site"
# Where the app is, seen from its copy of the site (served under /site/)
APP_LINK = "../"


def build(out: Path = OUT, base: str = "/", app: str = "") -> Path:
    """app: link to the app (its copy of the site); empty for the site hosted on its own."""
    if not base.startswith("/") or not base.endswith("/"):
        raise ValueError("base must start and end with '/', e.g. /ostudy/")
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(SITE, out)
    for source, target in FROM_APP.items():
        (out / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, out / target)
    # The 404 page is served for any missing path: its links start from the site's root
    not_found = out / "404.html"
    not_found.write_text(not_found.read_text(encoding="utf-8").replace('<base href="/">', f'<base href="{base}">'),
                         encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")   # GitHub Pages: serve the files as they are
    if app:
        script = out / "site.js"
        source = script.read_text(encoding="utf-8")
        if '  app: "",' not in source:
            raise ValueError("site.js: the app link of SITE is missing")
        script.write_text(source.replace('  app: "",', f'  app: "{app}",', 1), encoding="utf-8")
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", default="/", help="path the site is served under (default: /)")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    out = build(args.out, args.base)
    print(f"Site built in {out}")
    if PUBLIC.exists():
        print(f"Home page of the app built in {build(IN_APP, '/site/', app=APP_LINK)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
