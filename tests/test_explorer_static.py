"""Privacy and safety invariants of the static explorer (it runs on GitHub Pages)."""

import json
import re
from pathlib import Path

EXPLORER = Path(__file__).resolve().parents[1] / "explorer"
JS = {p.name: p.read_text(encoding="utf-8") for p in EXPLORER.glob("*.js")}
HTML = (EXPLORER / "index.html").read_text(encoding="utf-8")


def test_csp_allows_only_same_origin():
    csp = re.search(r'http-equiv="Content-Security-Policy"\s+content="([^"]+)"', HTML).group(1)
    for directive in ("default-src 'self'", "script-src 'self'", "connect-src 'self'", "form-action 'none'"):
        assert directive in csp
    assert "unsafe-inline" not in csp and "unsafe-eval" not in csp
    assert 'name="referrer" content="no-referrer"' in HTML


def test_no_external_scripts_or_styles():
    for tag in re.findall(r"<(?:script|link)[^>]+>", HTML):
        assert "http" not in tag, tag


def test_profile_never_leaves_the_page():
    code = "\n".join(JS.values())
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "localStorage", "sessionStorage",
                   "document.cookie", "sendBeacon", "XMLHttpRequest", "eval(", "new Function"):
        assert banned not in code, banned
    # the only network reads are the two catalogue files, by relative path
    assert re.findall(r"fetch\(([^,)]+)", code) == ["path"]
    assert re.findall(r'loadJson\("([^"]+)"\)', code) == ["data/entries.json", "data/cycles.json"]


def test_exported_data_files_are_valid():
    for name, key in (("entries.json", "entries"), ("cycles.json", "cycles")):
        data = json.loads((EXPLORER / "data" / name).read_text(encoding="utf-8"))
        assert data["schema"] == 1 and isinstance(data[key], list)
