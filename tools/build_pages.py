#!/usr/bin/env python3
"""Build a static copy of the PHP site for GitHub Pages.

Each PHP page is rendered with the PHP built-in server (one request per
language) and written as a static file next to its directory index:
  <page>/index.html  (English)   <page>/de.html   <page>/pl.html
Links between pages are rewritten to these files. Pages that need a server
side backend (patcher, setup, ngfw) are replaced by a notice page.

Usage: python3 tools/build_pages.py [output_dir]   (default: _site)
Requires: php (CLI) and python 3.
"""
import html
import http.cookiejar
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from urllib.parse import parse_qs, urldefrag, urljoin, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "_site"))
BASE_PATH = "/xiaomi/"          # project site path of github.com/<user>/xiaomi
LANGS = ["en", "de", "pl"]
RENDERED = ["", "hardware/", "changelog/", "flasher/", "mcu/"]
STUBS = ["patcher/", "setup/", "ngfw/"]
ALIASES = {"buy/": "hardware/", "purchase/": "hardware/", "tutorial/": ""}
COPY = ["assets", "flasher/assets", "mcu/fw", "mcu/style.css"]
MAIN_SITE = "https://visoire.com"   # root-absolute links of the production site (imprint, privacy)
HOST = "http://h"

STUB_TEXT = {
    "en": ("Not available on GitHub Pages",
           "This tool needs a server with PHP and Python and cannot run on static hosting. "
           "Use the BW Patcher web app or run this site locally, see the README.",
           "Open BW Patcher web app", "Back to the guide"),
    "de": ("Auf GitHub Pages nicht verfügbar",
           "Dieses Werkzeug braucht einen Server mit PHP und Python und läuft nicht auf statischem Hosting. "
           "Die BW-Patcher-Web-App nutzen oder die Seite lokal betreiben, siehe README.",
           "BW-Patcher-Web-App öffnen", "Zurück zur Anleitung"),
    "pl": ("Niedostępne na GitHub Pages",
           "To narzędzie wymaga serwera z PHP i Pythonem i nie działa na hostingu statycznym. "
           "Użyj aplikacji internetowej BW Patcher lub uruchom stronę lokalnie, zobacz README.",
           "Otwórz aplikację BW Patcher", "Wróć do przewodnika"),
}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def target(page, lang):
    """URL path of a page in a language."""
    return BASE_PATH + page + ("" if lang == "en" else lang + ".html")


def out_file(page, lang):
    return os.path.join(OUT, page, "index.html" if lang == "en" else lang + ".html")


def rewrite_links(doc, page, lang):
    base = HOST + BASE_PATH + page

    def sub(m):
        href = m.group(2)
        if not href or href.startswith(("mailto:", "tel:", "javascript:", "data:")):
            return m.group(0)
        if href.startswith("/") and not href.startswith("//") and not href.startswith(BASE_PATH):
            return m.group(1) + MAIN_SITE + href + m.group(3)
        url, frag = urldefrag(html.unescape(href))
        abs_url = urlparse(urljoin(base, url) if url else base)
        if abs_url.netloc != "h" or not abs_url.path.startswith(BASE_PATH):
            return m.group(0)
        rel = abs_url.path[len(BASE_PATH):]
        if rel.endswith("index.php"):
            rel = rel[: -len("index.php")]
        if rel and not rel.endswith("/"):
            return m.group(0)               # a file (asset), keep as is
        rel = ALIASES.get(rel, rel)
        if rel not in RENDERED + STUBS:
            return m.group(0)
        q_lang = parse_qs(abs_url.query).get("lang", [lang])[0]
        if q_lang not in LANGS:
            q_lang = lang
        new = target(rel, q_lang) + ("#" + frag if frag else "")
        return m.group(1) + html.escape(new, quote=True) + m.group(3)

    return re.sub(r'(<a\b[^>]*?\bhref=")([^"]*)(")', sub, doc)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def fetch(port, page, lang):
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar))
    url = f"http://127.0.0.1:{port}{BASE_PATH}{page}?lang={lang}"
    with opener.open(url, timeout=60) as r:
        return r.read().decode("utf-8")


def stub(page, lang):
    title, text, patcher_label, back = STUB_TEXT[lang]
    css = BASE_PATH + "assets/css/styles.css"
    return f"""<!DOCTYPE html>
<html lang="{lang}"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="robots" content="noindex">
<title>{html.escape(title)}</title><link rel="stylesheet" href="{css}">
<style>body{{display:flex;min-height:100vh;align-items:center;justify-content:center;padding:24px}}
.box{{max-width:560px;text-align:center}}.box a{{display:inline-block;margin:8px 6px}}</style></head>
<body><main class="box"><h1>{html.escape(title)}</h1><p>{html.escape(text)}</p>
<p><a class="btn btn-secondary" href="https://bw-patcher.streamlit.app/" target="_blank" rel="noopener">{html.escape(patcher_label)}</a>
<a class="btn btn-secondary" href="{target('', lang)}">{html.escape(back)}</a></p></main></body></html>
"""


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT)
    tmp = tempfile.mkdtemp()
    os.symlink(ROOT, os.path.join(tmp, BASE_PATH.strip("/")))
    port = free_port()
    server = subprocess.Popen(
        ["php", "-S", f"127.0.0.1:{port}", "-t", tmp],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        for page in RENDERED:
            for lang in LANGS:
                doc = rewrite_links(fetch(port, page, lang), page, lang)
                write(out_file(page, lang), doc)
                print("rendered", page or "/", lang, len(doc))
    finally:
        server.terminate()
        shutil.rmtree(tmp, ignore_errors=True)

    for page in STUBS:
        for lang in LANGS:
            write(out_file(page, lang), stub(page, lang))
    for alias, dest in ALIASES.items():
        for lang in LANGS:
            write(out_file(alias, lang), f'<!DOCTYPE html><meta charset="UTF-8"><meta http-equiv="refresh" '
                  f'content="0;url={target(dest, lang)}"><a href="{target(dest, lang)}">{target(dest, lang)}</a>')
    for item in COPY:
        src, dst = os.path.join(ROOT, item), os.path.join(OUT, item)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.isdir(src):
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("index.html", "index.php"))
        else:
            shutil.copy2(src, dst)
    write(os.path.join(OUT, ".nojekyll"), "")
    shutil.copy2(os.path.join(OUT, "index.html"), os.path.join(OUT, "404.html"))
    print("done:", OUT)


if __name__ == "__main__":
    main()
