#!/usr/bin/env python3
"""Builds the AGFO Panel copy of the screen (panel/public) from app/static. Run after every change there."""
import os
import re

R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
VARS = {"#fff": "ns-s", "#fafbfd": "ns-bg", "#f6f7f9": "ns-bg", "#eef2f7": "ns-s3", "#e3e8ef": "ns-line", "#cbd4e0": "ns-line2", "#17243a": "ns-ink", "#3f4d63": "ns-soft",
        "#5d6b80": "ns-mut", "#1d4ed8": "ns-ac", "#eaf0fe": "ns-acs", "#dde7fd": "ns-acs", "#b91c1c": "ns-err"}


def read(p):
    with open(os.path.join(R, p), encoding="utf-8") as f:
        return f.read()


def write(p, s):
    os.makedirs(os.path.dirname(os.path.join(R, p)), exist_ok=True)
    with open(os.path.join(R, p), "w", encoding="utf-8") as f:
        f.write(s)


def colours(css):
    """Fixed colours become the variables of the panel theme; text on a filled button stays white."""
    out = []
    for decl in re.split(r"([;{}])", css):
        m = re.match(r"\s*(--[\w-]+|[\w-]+)\s*:", decl)
        name = m.group(1) if m else ""
        if name.startswith("--") or (name == "color" and "#fff" in decl):
            out.append(decl)
            continue
        if name.startswith("background") or name == "border-color":
            decl = decl.replace("#14315c", "var(--ns-fill)")
            if name.startswith("background"):
                decl = decl.replace("#1d4ed8", "var(--ns-fill)")
        if not (name.startswith("background") and "#b91c1c" in decl):
            decl = re.sub(r"#[0-9a-f]{6}\b|#fff\b", lambda h: "var(--%s)" % VARS[h.group()] if h.group() in VARS else h.group(), decl)
        out.append(decl)
    return "".join(out)


src = read("app/static/app.css")
con, page = src[src.index(".acx { --s:"):src.index("/* page */")], src[src.index("/* page */"):]
page = re.sub(r"@media \(max-width: 960px\) \{\n.*?\n\}\n", "", page, flags=re.S)
page = "\n".join(l for l in page.replace("/* page */\n", "").split("\n") if not re.match(r"\.(page|agfo-nav|login)\b", l))
tail = read("tools/panel-tail.css").replace("/*PAGE*/", ".ak {\n" + colours(page) + "\n}")
write("panel/public/css/agfo/kayitlar.css", '@charset "UTF-8";\n/* Built by tools/panel-build.py; do not edit. */\n' + read("tools/panel-head.css") + colours(con) + tail)
write("panel/public/js/agfo/kayitlar-ekran.js", read("app/static/console.js"))
write("panel/public/js/agfo/kayitlar.js", read("app/static/app.js"))
