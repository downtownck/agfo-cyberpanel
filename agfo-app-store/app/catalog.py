# -*- coding: utf-8 -*-
"""Uygulama katalogu: her uygulama catalog/<id>.json dosyasindaki bir tarif.

Tarif bicimi (ozet):
{
  "id": "wordpress", "name": "WordPress", "category": "cms",
  "tagline": "...", "description": "...", "homepage": "...", "license": "GPL-2.0",
  "badge": "WP",                      # arayuzde gosterilen kisa rozet
  "install_mode": "cli" | "web",      # cli = tamamen otomatik, web = kurulum sihirbazi acilir
  "database": true,
  "requires": {"php": "7.4", "extensions": ["mysqli"]},
  "download": {"url": "...", "format": "tar.gz|zip", "strip": 1},
  "fields": [{"id": "admin_user", "label": "...", "type": "text|password|email", "default": "..."}],
  "steps": [ {...} ],
  "finish": {"path": "/wp-admin/", "note": "..."}
}
"""
from __future__ import annotations

import json
import os
import re

import store

ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")
REQUIRED = ("id", "name", "category", "download")
CATEGORIES = {
    "cms": "İçerik yönetimi",
    "shop": "E-ticaret",
    "crm": "CRM ve iş",
    "finance": "Muhasebe ve fatura",
    "project": "Proje ve görev",
    "support": "Destek masası",
    "learning": "Eğitim",
    "wiki": "Wiki ve bilgi",
    "forum": "Forum",
    "collab": "İşbirliği",
    "files": "Dosya ve medya",
    "mail": "E-posta",
    "analytics": "Analitik ve anket",
    "tools": "Araçlar",
}

_cache = {"items": None, "mtime": 0}


def _validate(data, path):
    for key in REQUIRED:
        if key not in data:
            raise ValueError("%s: '%s' alani eksik" % (os.path.basename(path), key))
    if not ID_RE.match(str(data["id"])):
        raise ValueError("%s: gecersiz id" % os.path.basename(path))
    if data.get("install_mode", "web") not in ("cli", "web"):
        raise ValueError("%s: install_mode cli veya web olmali" % data["id"])
    download = data.get("download") or {}
    if download.get("page"):
        if not str(download["page"]).startswith("https://") or not download.get("regex"):
            raise ValueError("%s: indirme sayfasi https olmali ve regex verilmeli" % data["id"])
        re.compile(download["regex"])
    elif download.get("github"):
        if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", str(download["github"])):
            raise ValueError("%s: gecersiz github deposu" % data["id"])
    elif not str(download.get("url", "")).startswith("https://"):
        raise ValueError("%s: indirme adresi https olmali" % data["id"])
    if download.get("format") not in ("tar.gz", "tgz", "zip", "tar.bz2", "file"):
        raise ValueError("%s: desteklenmeyen arsiv bicimi" % data["id"])
    return data


def load(force=False):
    """Katalogu diskten okur; dosyalar degismediyse onbellekten doner."""
    directory = store.CATALOG_DIR
    if not os.path.isdir(directory):
        return []
    newest = 0
    for name in os.listdir(directory):
        if name.endswith(".json"):
            try:
                newest = max(newest, os.path.getmtime(os.path.join(directory, name)))
            except OSError:
                pass
    try:
        newest = max(newest, os.path.getmtime(store.OVERRIDES_PATH))
    except OSError:
        pass
    local = store.LOCAL_CATALOG_DIR
    local_files = sorted(n for n in os.listdir(local) if n.endswith(".json")) if os.path.isdir(local) else []
    for name in local_files + [""]:
        try:
            newest = max(newest, os.path.getmtime(os.path.join(local, name)))
        except OSError:
            pass
    if not force and _cache["items"] is not None and newest <= _cache["mtime"]:
        return _cache["items"]
    overrides = store.load_overrides()

    items, errors, ids = [], [], set()
    paths = [os.path.join(directory, n) for n in sorted(os.listdir(directory)) if n.endswith(".json")]
    paths += [os.path.join(local, n) for n in local_files]
    for path in paths:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            data = _validate(data, path)
            fix = overrides.get(data["id"])
            if isinstance(fix, dict) and isinstance(fix.get("download"), dict):
                patched = dict(data, download=fix["download"])
                try:
                    data = _validate(patched, path)
                    data["download_override"] = True
                except ValueError as exc:
                    errors.append("duzeltme gecersiz (%s): %s" % (data["id"], exc))
            if data["id"] in ids:
                continue                  # yerel kayıt hazır katalogdakini ezmez
            ids.add(data["id"])
            items.append(data)
        except Exception as exc:
            errors.append(str(exc))
    if errors:
        store.audit("catalog_error", {"errors": errors[:10]})
    items.sort(key=lambda d: (d.get("category", ""), d.get("name", "").lower()))
    _cache["items"] = items
    _cache["mtime"] = newest
    return items


def get(app_id):
    for item in load():
        if item.get("id") == app_id:
            return item
    return None


def public_list():
    """Arayuze gonderilecek sade liste (adimlar haric)."""
    import health
    report = health.load()
    try:
        import icons
        have = icons.load_index()
    except Exception:
        have = {}
    out = []
    for item in load():
        if item.get("draft"):
            continue
        out.append({
            "id": item["id"],
            "name": item["name"],
            "badge": item.get("badge") or item["name"][:2].upper(),
            "category": item.get("category"),
            "category_label": CATEGORIES.get(item.get("category"), item.get("category")),
            "tagline": item.get("tagline", ""),
            "description": item.get("description", ""),
            "homepage": item.get("homepage", ""),
            "license": item.get("license", ""),
            "install_mode": item.get("install_mode", "web"),
            "database": bool(item.get("database", True)),
            "requires": item.get("requires", {}),
            "fields": item.get("fields", []),
            "tags": item.get("tags", []),
            "version_note": item.get("version_note", ""),
            "download_override": bool(item.get("download_override")),
            "web_root": item.get("web_root", ""),
            "health": health.badge(item["id"], report),
            "health_detail": _health_line(report.get(item["id"]) or {}),
            "icon": str(have[item["id"]].get("time", 1)) if item["id"] in have else "",
            "discovered": bool(item.get("discovered")),
        })
    return out


def categories():
    used = {}
    for item in load():
        key = item.get("category", "tools")
        used[key] = used.get(key, 0) + 1
    return [{"id": k, "label": CATEGORIES.get(k, k), "count": v}
            for k, v in sorted(used.items(), key=lambda kv: CATEGORIES.get(kv[0], kv[0]))]


def _health_line(entry):
    trial, package = entry.get("trial") or {}, entry.get("package") or {}
    if trial:
        return "deneme kurulumu: %s" % (trial.get("detail") or trial.get("status"))
    if package:
        bad = [c["text"] for c in package.get("checks", []) if c.get("level") != "ok"]
        return "paket testi: %s" % ("; ".join(bad[:2]) if bad else "sorunsuz")
    return ""
