"""The app's structure, held in place.

    py tests/test_ui.py

WHY THIS FILE EXISTS

On 9 October the app had six pages with six copies of the design tokens, the
figure font loaded on two of them, buttons under four class names, and 33 icons
from four libraries at four stroke weights. None of it was anyone's mistake; it
is what happens when a page can carry its own copy of something shared. The fix
made one stylesheet (ui/pepper.css), one icon helper and a shell split into
ui/*.js. These tests are what keep it that way: they fail the moment a page
grows its own token block, links a file that is not there, or a script stops
parsing. They read files only - no browser, no engine.
"""
import os
import re
import shutil
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "frontend-display")
PAGES = ["index.html", "assistant.html", "invoice.html", "payments.html",
         "people.html", "statement-setup.html"]


def _read(*parts):
    with open(os.path.join(APP, *parts), encoding="utf-8") as fh:
        return fh.read()


def _shell_js():
    names = re.findall(r'<script src="/ui/([^"]+)"></script>', _read("index.html"))
    return names, "\n".join(_read("ui", n) for n in names)


def t_every_page_links_the_one_stylesheet():
    for page in PAGES:
        assert '<link rel="stylesheet" href="/ui/pepper.css">' in _read(page), \
            "%s must take its look from ui/pepper.css" % page


def t_no_page_carries_its_own_token_block():
    """A page may set a variable of its own (--nav-w, --focus); it may not redefine
    a shared token. That copy is exactly how six pages drifted into six looks."""
    shared = set(re.findall(r"(--[a-z-]+):", _read("ui", "pepper.css")))
    for page in PAGES + ["ui/shell.css"]:
        text = _read(*page.split("/"))
        for block in re.findall(r":root\{([^}]*)\}", text):
            mine = set(re.findall(r"(--[a-z-]+):", block)) & shared
            assert not mine, "%s redefines shared tokens %s" % (page, sorted(mine))


def t_every_linked_ui_file_exists():
    for page in PAGES:
        for ref in re.findall(r'(?:href|src)="/ui/([^"]+)"', _read(page)):
            assert os.path.exists(os.path.join(APP, "ui", ref)), \
                "%s links /ui/%s, which is not there" % (page, ref)


def t_the_retired_forest_palette_is_gone():
    """The brand is navy/blue (founder, 2026-10-09). Forest, lime and pepper green
    must not come back, on screen or in a shadow."""
    retired = ["#1C3828", "#C5DE27", "#3ABE7C", "#ECF4E9", "#1F3A2E", "28,56,40"]
    files = PAGES + ["ui/" + n for n in os.listdir(os.path.join(APP, "ui"))]
    for f in files:
        text = _read(*f.split("/")).upper()
        for colour in retired:
            assert colour.upper() not in text, "%s still uses %s" % (f, colour)


def t_the_type_is_inter_and_space_grotesk_everywhere():
    """Type (founder, 2026-10-15): Space Grotesk for page titles, card titles, big figures
    and the brand; Inter for everything else - amounts too, with tabular figures. Every page loads the same font
    link; no rule names a family past the tokens, so a retired face cannot survive in one
    corner. The Category 2 faces (Graphik, Neue Haas, Sohne, Suisse) are trial builds -
    personal use only, and with no pound, euro, dollar or bracket glyphs at all."""
    links = {re.search(r'href="(https://fonts\.googleapis\.com/[^"]+)"', _read(p)).group(1)
             for p in PAGES}
    assert len(links) == 1, "every page loads the same fonts: %s" % links
    link = links.pop()
    assert "family=Inter:" in link and "family=Space+Grotesk:" in link, link
    css = _read("ui", "pepper.css")
    assert '--display:"Space Grotesk"' in css and '--sans:"Inter"' in css \
        and '--mono:"Inter"' in css and "tabular-nums" in css, \
        "the tokens carry the type, and figures are tabular"
    retired = ["Newsreader", "Public Sans", "Public+Sans", "Spline", "Georgia", "Graphik",
               "Plus Jakarta", "Plus+Jakarta",
               "Neue Haas", "Sohne", "Söhne", "Suisse"]
    files = PAGES + ["ui/" + n for n in os.listdir(os.path.join(APP, "ui"))]
    for f in files:
        text = _read(*f.split("/"))
        for face in retired:
            assert face not in text, "%s still names %s" % (f, face)


def t_every_page_carries_the_same_octopus():
    """The logo went blue and white on 2026-10-09. Every page carries the same
    16/32/48 favicon frames, and the old white-on-black octopus is nowhere."""
    sets = {}
    for page in PAGES:
        links = re.findall(r'<link rel="icon"[^>]*href="(data:image/png;base64,[^"]+)"', _read(page))
        assert len(links) == 3, "%s should carry the 16/32/48 favicon, has %d" % (page, len(links))
        sets[page] = links
    first = sets[PAGES[0]]
    for page, links in sets.items():
        assert links == first, "%s carries a different favicon from index.html" % page
    old = "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAATD0lEQVR42u1bebAV1Zn"   # the black logo
    for page in PAGES:
        assert old not in _read(page), "%s still carries the old black octopus" % page


def t_every_icon_the_shell_asks_for_is_drawn():
    _names, js = _shell_js()
    a = js.index("const ICON = {")
    drawn = set(re.findall(r"(?m)^\s{2}([A-Za-z]+):", js[a:js.index("};", a)]))
    asked = set(re.findall(r"ICON\.([A-Za-z]+)", js)) | set(re.findall(r"icon:'([A-Za-z]+)'", js))
    missing = asked - drawn
    assert not missing, "icons used but not drawn: %s" % sorted(missing)


def t_the_shell_scripts_parse_and_start_last():
    """ui/start.js paints and starts the app, and it must load LAST: a screen file
    loaded after it could be called before it exists, or reset state start-up had
    already loaded. (This failed for real when close.js and settings.js were added
    after the file that held boot().)"""
    names, js = _shell_js()
    assert names and names[-1] == "start.js", \
        "ui/start.js must be the last script index.html loads, got: %s" % names
    assert _read("ui", "start.js").rstrip().endswith("boot();"), \
        "boot() must start after every file has loaded"
    for n in names[:-1]:
        top = [l for l in _read("ui", n).splitlines() if l in ("boot();", "render();")]
        assert not top, "%s starts or paints the app at load time (%s); only start.js may" % (n, top)
    node = shutil.which("node")
    if not node:
        return                      # parsing is checked where node exists
    for n in names:
        r = subprocess.run([node, "--check", os.path.join(APP, "ui", n)],
                           capture_output=True, text=True)
        assert r.returncode == 0, "%s does not parse: %s" % (n, r.stderr[:200])


TESTS = [v for k, v in sorted(globals().items()) if k.startswith("t_") and callable(v)]

if __name__ == "__main__":
    failed = 0
    for t in TESTS:
        try:
            t()
            print("  PASS  %s" % t.__name__)
        except Exception as e:
            failed += 1
            print("  FAIL  %s - %s" % (t.__name__, str(e)[:170]))
    print("\n%d/%d passed" % (len(TESTS) - failed, len(TESTS)))
    raise SystemExit(1 if failed else 0)
