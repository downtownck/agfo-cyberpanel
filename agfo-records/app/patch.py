#!/usr/bin/env python3
"""Marked changes in files of other programs. patch.py vhost add|del FILE [PORT]  /  patch.py menu add|del FILE [URL [CONFIG]]"""
import json
import os
import re
import sys

BLOCK = """
# agfo-records:start
extprocessor agforecords {
  type                    proxy
  address                 http://127.0.0.1:%s
  maxConns                60
  pcKeepAliveTimeout      60
  initTimeout             330
  retryTimeout            0
  respBuffer              0
}

context /kayitlar/ {
  type                    proxy
  handler                 agforecords
  addDefaultCharset       off
}
# agfo-records:end
"""


def replace(path, body, mode=None):
    old = os.stat(path) if os.path.exists(path) else None
    fd = os.open(path + ".agfo-tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(body)
    if old:
        os.chmod(path + ".agfo-tmp", old.st_mode & 0o7777)
        os.chown(path + ".agfo-tmp", old.st_uid, old.st_gid)
    os.replace(path + ".agfo-tmp", path)


def vhost(add, path, port="18150"):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    new = re.sub(r"\n?# agfo-records:start.*?# agfo-records:end\n?", "\n", text, flags=re.S).rstrip("\n") + "\n"
    if add:
        new += BLOCK % int(port)
    if new != text:
        replace(path, new)
        print("degisti")


def menu(add, path, url="", config=""):
    try:
        with open(path, encoding="utf-8") as f:
            items = json.load(f)
    except FileNotFoundError:
        items = []
    if not isinstance(items, list):
        sys.exit("beklenmeyen dosya: " + path)
    items = [e for e in items if not (isinstance(e, dict) and e.get("agfo_slug") == "agfo-records")]
    if add:
        if config:  # the sign-in key is read here, so it never appears in a command line
            with open(config, encoding="utf-8") as f:
                url += "#k=" + json.load(f)["menu_key"]
        items.append({"agfo_slug": "agfo-records", "server": "Netcup", "label": "Kay\u0131tlar", "icon": "inbox", "url": url})
    os.makedirs(os.path.dirname(path), exist_ok=True)
    replace(path, json.dumps(items, ensure_ascii=False, indent=1) + "\n")
    if config:
        os.chmod(path, 0o600)


if __name__ == "__main__":
    {"vhost": vhost, "menu": menu}[sys.argv[1]](sys.argv[2] == "add", *sys.argv[3:])
