"""Keşif: new self-hosted web apps worth adding to the catalog.

Sources
- awesome-selfhosted-data (curated list with GitHub stars, last update, licence, platform)
- GitHub search: repositories created recently with the self-hosted topic and enough stars

Candidates that pass the criteria and are not in the catalog are listed. A candidate can be turned into a
draft catalog entry (config/catalog-local/<id>.json, "draft": true), checked with the existing health tests,
then published to the store. Python 3.8, standard library only.
"""
import io
import json
import os
import re
import ssl
import tarfile
import threading
import time
import urllib.parse
import urllib.request

import catalog
import store

STATE_PATH = os.path.join(store.CONFIG_DIR, "discover.json")
LOCAL_DIR = store.LOCAL_CATALOG_DIR
DATA_TARBALL = "https://codeload.github.com/awesome-selfhosted/awesome-selfhosted-data/tar.gz/refs/heads/master"
GITHUB_API = "https://api.github.com"
UA = "AGFO-App-Store"
DEFAULTS = {"min_stars": 300, "max_idle_days": 365, "php_only": True, "free_only": True, "no_3rdparty": True,
            "github_new": True, "github_min_stars": 150, "github_created_days": 180, "auto_daily": True}
TAG_CATEGORY = [("content management", "cms"), ("blogging", "cms"), ("static site", "cms"), ("e-commerce", "shop"),
                ("wiki", "wiki"), ("knowledge", "wiki"), ("forum", "forum"), ("learning", "learning"),
                ("education", "learning"), ("ticketing", "support"), ("help desk", "support"), ("project", "project"),
                ("task", "project"), ("money", "finance"), ("accounting", "finance"), ("invoic", "finance"),
                ("crm", "crm"), ("resource planning", "crm"), ("communication", "collab"), ("social", "collab"),
                ("groupware", "collab"), ("file", "files"), ("photo", "files"), ("gallery", "files"), ("media", "files"),
                ("email", "mail"), ("mail", "mail"), ("analytics", "analytics"), ("poll", "analytics"),
                ("survey", "analytics")]
_RUN = {"running": False}
_LOCK = threading.Lock()


class DiscoverError(Exception):
    pass


# ------------------------------------------------------------------ durum
def _load():
    try:
        with open(STATE_PATH, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        d = {}
    d.setdefault("settings", {})
    for k, v in DEFAULTS.items():
        d["settings"].setdefault(k, v)
    d.setdefault("seen", {})
    d.setdefault("dismissed", [])
    d.setdefault("candidates", [])
    return d


def _save(d):
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_PATH)


def settings_set(values):
    d = _load()
    s = d["settings"]
    for k, v in (values or {}).items():
        if k not in DEFAULTS:
            continue
        if isinstance(DEFAULTS[k], bool):
            s[k] = bool(v)
        else:
            try:
                s[k] = max(0, min(int(v), 1000000))
            except (TypeError, ValueError):
                raise DiscoverError("Geçersiz değer: %s" % k)
    _save(d)
    return d["settings"]


# ------------------------------------------------------------------ kaynaklar
def _http(url, limit=40 * 1024 * 1024, accept=None):
    headers = {"User-Agent": UA}
    if accept:
        headers["Accept"] = accept
    token = (store.CFG.get("network", "github_token", default="") or "").strip()
    if token and url.startswith(GITHUB_API):
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=60, context=ssl.create_default_context()) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise DiscoverError("yanıt çok büyük: %s" % url)
    return data


def _scalar(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        v = v[1:-1]
    if v in ("true", "false"):
        return v == "true"
    if re.match(r"^-?\d+$", v):
        return int(v)
    return v


def _yaml(text):
    """Enough YAML for awesome-selfhosted software files (scalars, lists, one level of mapping)."""
    d, key = {}, None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"^\s*-\s+(.*)$", line)
        if m and key:
            if not isinstance(d.get(key), list):
                d[key] = []
            d[key].append(_scalar(m.group(1)))
            continue
        if line.startswith((" ", "\t")) and key:
            k, _, v = line.strip().partition(":")
            if not isinstance(d.get(key), dict):
                d[key] = {}
            d[key][_scalar(k)] = _scalar(v)
            continue
        k, _, v = line.partition(":")
        key = k.strip()
        d[key] = _scalar(v) if v.strip() else None
    return d


def _days_since(date):
    try:
        return int((time.time() - time.mktime(time.strptime(str(date)[:10], "%Y-%m-%d"))) / 86400)
    except (ValueError, OverflowError):
        return 99999


def _gh_repo(url):
    m = re.match(r"^https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$", str(url or ""))
    return ("%s/%s" % (m.group(1), m.group(2))) if m else ""


def _host(url):
    try:
        return urllib.parse.urlparse(str(url)).netloc.lower().replace("www.", "")
    except ValueError:
        return ""


def _norm(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _known():
    names, hosts, repos = set(), set(), set()
    for a in catalog.load():
        names.add(_norm(a.get("name", "")))
        names.add(_norm(a.get("id", "")))
        h = _host(a.get("homepage", ""))
        if h:
            hosts.add(h)
        dl = a.get("download") or {}
        if dl.get("github"):
            repos.add(str(dl["github"]).lower())
        r = re.match(r"https://(?:github\.com|codeload\.github\.com|raw\.githubusercontent\.com)/([^/]+/[^/]+)/", str(dl.get("url", "")))
        if r:
            repos.add(r.group(1).lower())
    return names, hosts, repos


def _from_awesome(s, log):
    raw = _http(DATA_TARBALL)
    out = []
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as t:
        for m in t.getmembers():
            if not re.search(r"/software/[^/]+\.ya?ml$", m.name) or not m.isfile() or m.size > 200000:
                continue
            try:
                d = _yaml(t.extractfile(m).read().decode("utf-8", "replace"))
            except Exception:
                continue
            plats = [str(x) for x in (d.get("platforms") or [])]
            lic = [str(x) for x in (d.get("licenses") or [])]
            stars = d.get("stargazers_count") if isinstance(d.get("stargazers_count"), int) else 0
            idle = _days_since(d.get("updated_at"))
            if s["php_only"] and "PHP" not in plats:
                continue
            if s["free_only"] and any("proprietary" in x.lower() for x in lic):
                continue
            if s["no_3rdparty"] and d.get("depends_3rdparty"):
                continue
            if d.get("archived") or stars < s["min_stars"] or idle > s["max_idle_days"]:
                continue
            hist = d.get("commit_history") if isinstance(d.get("commit_history"), dict) else {}
            commits = sum(v for v in hist.values() if isinstance(v, int))
            out.append({"key": "as:" + _norm(d.get("name")), "name": str(d.get("name", ""))[:80],
                        "description": str(d.get("description", ""))[:300], "website": str(d.get("website_url") or ""),
                        "source": str(d.get("source_code_url") or ""), "licenses": lic[:3], "platforms": plats[:5],
                        "tags": [str(x) for x in (d.get("tags") or [])][:4], "stars": stars,
                        "updated": str(d.get("updated_at") or "")[:10], "commits_year": commits,
                        "icon_url": str(d.get("icon_url") or ""), "origin": "awesome-selfhosted"})
    log("awesome-selfhosted: %d uygun" % len(out))
    return out


def _from_github(s, log):
    since = time.strftime("%Y-%m-%d", time.gmtime(time.time() - s["github_created_days"] * 86400))
    out, seen = [], set()
    for topic in ("self-hosted", "selfhosted"):
        q = "topic:%s created:>%s stars:>=%d archived:false%s" % (topic, since, s["github_min_stars"],
                                                                  " language:PHP" if s["php_only"] else "")
        url = "%s/search/repositories?q=%s&sort=stars&order=desc&per_page=50" % (GITHUB_API, urllib.parse.quote(q))
        try:
            data = json.loads(_http(url, 5 * 1024 * 1024, "application/vnd.github+json").decode("utf-8"))
        except Exception as exc:
            log("GitHub araması: %s" % exc)
            continue
        for r in data.get("items") or []:
            full = r.get("full_name", "")
            if full.lower() in seen:
                continue
            seen.add(full.lower())
            lic = ((r.get("license") or {}).get("spdx_id") or "")
            if s["free_only"] and lic in ("", "NOASSERTION"):
                continue
            out.append({"key": "gh:" + full.lower(), "name": r.get("name", "")[:80],
                        "description": str(r.get("description") or "")[:300],
                        "website": r.get("homepage") or r.get("html_url", ""), "source": r.get("html_url", ""),
                        "licenses": [lic] if lic else [], "platforms": [r.get("language") or ""], "tags": (r.get("topics") or [])[:4],
                        "stars": int(r.get("stargazers_count") or 0), "updated": str(r.get("pushed_at") or "")[:10],
                        "created": str(r.get("created_at") or "")[:10], "commits_year": 0, "icon_url": "",
                        "origin": "github-new"})
    log("GitHub yeni depolar: %d uygun" % len(out))
    return out


# ------------------------------------------------------------------ tarama
def run(log=lambda m: None):
    with _LOCK:
        if _RUN["running"]:
            raise DiscoverError("Tarama zaten sürüyor")
        _RUN["running"] = True
    try:
        d = _load()
        s = d["settings"]
        first = not d.get("last_run")
        if first:
            d["baseline"] = int(time.time())
        found, errors = [], []
        try:
            found += _from_awesome(s, log)
        except Exception as exc:
            errors.append("awesome-selfhosted: %s" % str(exc)[:200])
        if s["github_new"]:
            try:
                found += _from_github(s, log)
            except Exception as exc:
                errors.append("GitHub: %s" % str(exc)[:200])
        names, hosts, repos = _known()
        drafted = {e.get("discovered", {}).get("key") for e in _local_entries()}
        cands, keys = [], set()
        for c in found:
            repo = _gh_repo(c["source"]).lower()
            if c["key"] in keys or (repo and "gh:" + repo in keys):
                continue
            if _norm(c["name"]) in names or (repo and repo in repos) or (_host(c["website"]) in hosts and _host(c["website"]) not in ("github.com", "")):
                continue
            if c["key"] in d["dismissed"]:
                continue
            keys.add(c["key"])
            if repo:
                keys.add("gh:" + repo)
            c["repo"] = repo
            first_seen = d["seen"].get(c["key"]) or int(time.time())
            d["seen"][c["key"]] = first_seen
            c["new"] = first_seen > d.get("baseline", 0) + 60 and time.time() - first_seen < 7 * 86400
            c["first_seen"] = first_seen
            c["drafted"] = c["key"] in drafted
            c["score"] = c["stars"] + 5 * c.get("commits_year", 0)
            cands.append(c)
        cands.sort(key=lambda c: (not c["new"], -c["score"]))
        d.update(candidates=cands[:400], last_run=int(time.time()), errors=errors,
                 counts={"found": len(found), "listed": len(cands), "new": sum(1 for c in cands if c["new"])})
        _save(d)
        store.audit("discover_run", d["counts"])
        return status()
    finally:
        _RUN["running"] = False


def status():
    d = _load()
    return {"settings": d["settings"], "last_run": d.get("last_run"), "errors": d.get("errors", []),
            "counts": d.get("counts", {}), "running": _RUN["running"], "candidates": d["candidates"],
            "drafts": [_draft_view(e) for e in _local_entries()], "dismissed": len(d["dismissed"])}


def dismiss(key, undo=False):
    d = _load()
    if undo:
        d["dismissed"] = [k for k in d["dismissed"] if k != key]
    elif key not in d["dismissed"]:
        d["dismissed"].append(key)
        d["candidates"] = [c for c in d["candidates"] if c["key"] != key]
    _save(d)
    return {"dismissed": len(d["dismissed"])}


def background_loop(log):
    """Daily scan while the service runs (first one ten minutes after start)."""
    def loop():
        time.sleep(600)
        while True:
            try:
                d = _load()
                if d["settings"].get("auto_daily") and time.time() - (d.get("last_run") or 0) > 23 * 3600:
                    run(log)
            except Exception as exc:
                log("keşif taraması: %s" % exc)
            time.sleep(3600)
    threading.Thread(target=loop, daemon=True, name="discover").start()


# ------------------------------------------------------------------ taslaklar
def _local_entries():
    out = []
    if not os.path.isdir(LOCAL_DIR):
        return out
    for n in sorted(os.listdir(LOCAL_DIR)):
        if n.endswith(".json"):
            try:
                with open(os.path.join(LOCAL_DIR, n), encoding="utf-8") as fh:
                    e = json.load(fh)
                if isinstance(e, dict) and e.get("discovered"):
                    out.append(e)
            except (OSError, ValueError):
                pass
    return out


def _draft_view(e):
    import health
    return {"id": e["id"], "name": e["name"], "draft": bool(e.get("draft")), "homepage": e.get("homepage", ""),
            "download": e.get("download", {}), "category": e.get("category"), "discovered": e.get("discovered", {}),
            "health": health.badge(e["id"]), "tagline": e.get("tagline", ""),
            "recipe": (e.get("discovered") or {}).get("recipe", [])}


def _category(tags, desc):
    text = (" ".join(tags) + " " + desc).lower()
    for needle, cat in TAG_CATEGORY:
        if needle in text:
            return cat
    return "tools"


def _download_for(repo):
    """Download spec for a GitHub project: release package if any, else the newest tag's source archive."""
    rel = None
    try:
        rel = json.loads(_http("%s/repos/%s/releases/latest" % (GITHUB_API, repo), 2 * 1024 * 1024,
                               "application/vnd.github+json").decode("utf-8"))
    except Exception:
        rel = None
    if rel and rel.get("assets"):
        assets = [a.get("name", "") for a in rel["assets"]]
        for ext, fmt in ((r"\.zip$", "zip"), (r"\.tar\.gz$", "tar.gz"), (r"\.tgz$", "tgz")):
            names = [n for n in assets if re.search(ext, n, re.I) and not re.search(r"(src|source|debug|docs?)[._-]", n, re.I)]
            if names:
                pat = "^" + re.sub(r"\d+", lambda m: r"\d+", re.escape(names[0])) + "$"
                return {"github": repo, "asset": pat, "format": fmt, "strip": "auto"}, rel.get("tag_name", "")
    tag = (rel or {}).get("tag_name")
    if not tag:
        try:
            tags = json.loads(_http("%s/repos/%s/tags?per_page=1" % (GITHUB_API, repo), 1024 * 1024,
                                    "application/vnd.github+json").decode("utf-8"))
            tag = tags[0]["name"] if tags else ""
        except Exception:
            tag = ""
    if not tag:
        raise DiscoverError("Projenin indirilebilir bir sürümü yok (GitHub'da sürüm ya da etiket bulunamadı)")
    return {"url": "https://github.com/%s/archive/refs/tags/%s.tar.gz" % (repo, urllib.parse.quote(tag)),
            "format": "tar.gz", "strip": 1}, tag


def _unique_id(name):
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "app"
    ids = {a["id"] for a in catalog.load()}
    i, cand = 2, base
    while cand in ids or os.path.exists(os.path.join(LOCAL_DIR, cand + ".json")):
        cand, i = "%s-%d" % (base, i), i + 1
    return cand


def make_draft(key):
    d = _load()
    c = next((x for x in d["candidates"] if x["key"] == key), None)
    if not c:
        raise DiscoverError("Aday bulunamadı; yeniden tarayın")
    if not c.get("repo"):
        raise DiscoverError("Kaynak kodu GitHub'da olmayan projeler için taslak otomatik hazırlanamıyor")
    dl, version = _download_for(c["repo"])
    app_id = _unique_id(c["name"])
    words = re.findall(r"[A-Za-z0-9]+", c["name"])
    badge = ("".join(w[0] for w in words[:2]) if len(words) > 1 else c["name"][:2]).upper()
    entry = {"id": app_id, "name": c["name"], "badge": badge, "category": _category(c.get("tags", []), c.get("description", "")),
             "tagline": c.get("description", "")[:90], "description": c.get("description", ""),
             "homepage": c.get("website") or c.get("source"), "license": ", ".join(c.get("licenses") or [])[:60],
             "install_mode": "web", "tags": [], "requires": {"php": "8.2"}, "download": dl, "fields": [], "steps": [],
             "finish": {"path": "/", "note": "Kurulum sihirbazını tamamlayın."}, "database": True,
             "version_note": version[:30], "draft": True,
             "discovered": {"key": key, "origin": c["origin"], "source": c.get("source"), "stars": c.get("stars"),
                            "at": int(time.time())}}
    try:
        import ai
        if ai.configured_provider():
            data, _, _ = ai._ask(DRAFT_SYSTEM, json.dumps({"ad": c["name"], "aciklama": c.get("description"),
                                                            "etiketler": c.get("tags"), "kaynak": c.get("source")},
                                                           ensure_ascii=False))
            if isinstance(data, dict):
                if str(data.get("kisa", "")).strip():
                    entry["tagline"] = str(data["kisa"]).strip()[:90]
                if str(data.get("aciklama", "")).strip():
                    entry["description"] = str(data["aciklama"]).strip()[:400]
                if data.get("kategori") in catalog.CATEGORIES:
                    entry["category"] = data["kategori"]
                if re.match(r"^[78]\.\d$", str(data.get("php", ""))):
                    entry["requires"]["php"] = str(data["php"])
                if isinstance(data.get("veritabani"), bool):
                    entry["database"] = data["veritabani"]
    except Exception:
        pass
    catalog._validate(dict(entry), app_id + ".json")
    import health
    import recipe
    try:
        facts = recipe.inspect(entry)
        entry, notes = recipe.build(entry, facts)
        entry["discovered"]["recipe"] = notes
    except ValueError as exc:
        raise DiscoverError(str(exc))
    except Exception as exc:
        raise DiscoverError("Paket incelenemedi: %s" % str(exc)[:200])
    res = health.package_check(entry)
    for _ in range(2):                    # denetimin bulduğu ayarları uygula, yeniden dene
        fix = dict(res.get("suggest") or {})
        if res.get("php_detected") and health._ver(res["php_detected"]) > health._ver(entry["requires"]["php"]):
            entry["requires"]["php"] = res["php_detected"]
            fix["php"] = res["php_detected"]
        if not fix:
            break
        entry.update(res.get("suggest") or {})
        res = health.package_check(entry)
    _write(app_id, entry)
    health._save_entry(app_id, "package", res)
    catalog.load(force=True)
    store.audit("discover_draft", {"key": key, "app": app_id, "package": res.get("status")})
    view = _draft_view(entry)
    view["checks"] = res.get("checks", [])
    view["recipe"] = entry["discovered"].get("recipe", [])
    if res.get("status") in ("ok", "warn") and health.test_domain():
        try:
            view["trial_job"] = health.start("trial", [app_id])   # deneme kurulumu kendiliğinden başlar
        except Exception as exc:
            view["trial_error"] = str(exc)[:200]
    return view


def _write(app_id, entry):
    os.makedirs(LOCAL_DIR, exist_ok=True)
    tmp = os.path.join(LOCAL_DIR, ".%s.tmp" % app_id)
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(entry, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, os.path.join(LOCAL_DIR, app_id + ".json"))


DRAFT_SYSTEM = ("Bir web uygulaması kataloğu için kayıt hazırlıyorsun. Yalnızca JSON döndür: "
                '{"kisa": "en çok 80 karakter Türkçe tek cümle", "aciklama": "en çok 2 cümle Türkçe açıklama", '
                '"kategori": "cms|shop|crm|finance|project|support|learning|wiki|forum|collab|files|mail|analytics|tools", '
                '"php": "en düşük PHP sürümü, örn. 8.2", "veritabani": true/false}. Emin olmadığın alanı boş bırak.')


def _entry_path(app_id):
    if not re.match(r"^[a-z0-9-]{1,64}$", app_id or ""):
        raise DiscoverError("Geçersiz uygulama")
    p = os.path.join(LOCAL_DIR, app_id + ".json")
    if not os.path.isfile(p):
        raise DiscoverError("Taslak bulunamadı")
    with open(p, encoding="utf-8") as fh:
        e = json.load(fh)
    if not e.get("discovered"):
        raise DiscoverError("Bu kayıt keşiften gelmiyor")
    return p, e


def publish(app_id, on=True):
    p, e = _entry_path(app_id)
    if on:
        import health
        entry = health.load().get(app_id) or {}
        pkg, trial = entry.get("package") or {}, entry.get("trial") or {}
        if pkg.get("status") not in ("ok", "warn"):
            raise DiscoverError("Paket denetimi geçmeden mağazaya eklenemez")
        if not health.test_domain():
            raise DiscoverError("Deneme kurulumu için App Store ayarlarında test alan adı tanımlayın")
        if trial.get("status") != "ok":
            raise DiscoverError("Deneme kurulumu geçmeden mağazaya eklenemez")
    e["draft"] = not on
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(e, fh, ensure_ascii=False, indent=2)
    catalog.load(force=True)
    store.audit("discover_publish" if on else "discover_unpublish", {"app": app_id})
    return _draft_view(e)


def remove(app_id):
    p, e = _entry_path(app_id)
    trash = os.path.join(LOCAL_DIR, ".removed")
    os.makedirs(trash, exist_ok=True)
    os.replace(p, os.path.join(trash, "%s-%d.json" % (app_id, int(time.time()))))
    catalog.load(force=True)
    store.audit("discover_remove", {"app": app_id})
    return {"removed": app_id}


def rebuild(app_id):
    """Re-inspect a draft's package and rewrite its install recipe (then package check, trial if possible)."""
    import health
    import recipe
    p, e = _entry_path(app_id)
    e.pop("web_root", None)
    e["steps"] = []
    try:
        e, notes = recipe.build(e, recipe.inspect(e))
    except ValueError as exc:
        raise DiscoverError(str(exc))
    e["discovered"]["recipe"] = notes
    e["draft"] = True
    res = health.package_check(e)
    _write(app_id, e)
    health._save_entry(app_id, "package", res)
    catalog.load(force=True)
    store.audit("discover_rebuild", {"app": app_id, "package": res.get("status")})
    view = _draft_view(e)
    view["checks"] = res.get("checks", [])
    if res.get("status") in ("ok", "warn") and health.test_domain():
        try:
            view["trial_job"] = health.start("trial", [app_id])
        except Exception as exc:
            view["trial_error"] = str(exc)[:200]
    return view
