"""Install recipe from the package itself: downloads the release, looks at what is inside and writes
web_root, PHP version, extensions, Composer, Laravel .env / key / migrations, the setup wizard address.

Used for apps found by Keşif. The result is still checked by the package check and a trial install.
Python 3.8, standard library only.
"""
import json
import os
import re
import shutil
import tempfile

import installer
import store

WIZARD = ("install", "installer", "setup", "install.php", "setup.php", "installer.php")


def _read(path, limit=200000):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return ""


def _env_example(root):
    for name in (".env.example", ".env.dist", ".env.sample", "env.example"):
        if os.path.isfile(os.path.join(root, name)):
            return name
    return ""


def _env_values(text):
    out = {}
    for line in text.splitlines():
        m = re.match(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip().strip("'\"")
    return out


def inspect(app, log=lambda m: None):
    """Download and unpack the app; return facts about its layout (nothing is installed)."""
    work = tempfile.mkdtemp(prefix="agfo-recipe-", dir=store.WORK_DIR)
    facts = {"kind": "plain", "notes": []}
    try:
        spec = installer.resolve_download(app["download"], log)
        archive = os.path.join(work, "paket")
        installer.download(spec["url"], archive, log)
        fmt = spec.get("format", "tar.gz")
        installer.check_archive(archive, fmt)
        root = os.path.join(work, "kok")
        os.makedirs(root)
        strip = spec.get("strip")
        installer.extract(archive, fmt, root, strip if strip == "auto" else int(strip or 0), log, spec.get("only", ""))
        entries = set(os.listdir(root))
        facts["entries"] = sorted(entries)[:40]
        php_files = [e for e in entries if e.endswith(".php")]
        has_php = bool(php_files) or any(f.endswith(".php") for _, _, fs in os.walk(root) for f in fs[:200])
        facts["php"] = has_php
        # web kökü
        for folder in ("public", "web", "htdocs", "www", "public_html"):
            if os.path.isfile(os.path.join(root, folder, "index.php")) and "index.php" not in entries:
                facts["web_root"] = folder
                break
        base = os.path.join(root, facts.get("web_root", ""))
        # composer
        comp = {}
        if "composer.json" in entries:
            try:
                comp = json.loads(_read(os.path.join(root, "composer.json")))
            except ValueError:
                comp = {}
        req = comp.get("require") or {}
        facts["php_min"] = _php_min(str(req.get("php", "")))
        facts["extensions"] = sorted({k[4:] for k in req if k.startswith("ext-")} - {"json", "pdo", "ctype", "tokenizer"})
        deps = [k for k in req if k != "php" and not k.startswith(("ext-", "lib-"))]
        facts["needs_composer"] = bool(deps) and not os.path.isfile(os.path.join(root, "vendor", "autoload.php"))
        # framework
        envx = _env_example(root)
        facts["env_example"] = envx
        env = _env_values(_read(os.path.join(root, envx))) if envx else {}
        if "artisan" in entries and ("laravel/framework" in req or os.path.isdir(os.path.join(root, "bootstrap"))):
            facts["kind"] = "laravel"
            facts["db"] = (env.get("DB_CONNECTION") or "mysql").lower()
            facts["sqlite_file"] = env.get("DB_DATABASE", "") if facts["db"] == "sqlite" else ""
        elif os.path.isfile(os.path.join(root, "bin", "console")) and "symfony/framework-bundle" in req:
            facts["kind"] = "symfony"
        # kurulum sihirbazı
        for w in WIZARD:
            if os.path.exists(os.path.join(base, w)):
                facts["wizard"] = "/" + w.replace(".php", ".php")
                break
        if os.path.isdir(os.path.join(root, "node_modules")) is False and "package.json" in entries and not has_php:
            facts["notes"].append("Node.js uygulaması")
        if "Dockerfile" in entries and not has_php:
            facts["notes"].append("yalnız Docker ile çalışıyor")
        return facts
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _php_min(constraint):
    vs = re.findall(r"(\d+)\.(\d+)", constraint or "")
    if not vs:
        return ""
    return "%s.%s" % min((int(a), int(b)) for a, b in vs)


def build(entry, facts):
    """Fill entry (catalog dict) from facts. Returns (entry, notes). Raises ValueError when it cannot run here."""
    if not facts.get("php"):
        why = ", ".join(facts.get("notes") or []) or "PHP dosyası yok"
        raise ValueError("Bu uygulama PHP sitesi olarak kurulamaz (%s)" % why)
    notes = []
    steps = []
    if facts.get("web_root"):
        entry["web_root"] = facts["web_root"]
        notes.append("web kökü %s/" % facts["web_root"])
        if facts.get("kind") in ("laravel", "symfony"):
            entry["front"] = "shim"           # alt klasöre kurulumda adresler doğru çözülsün
            notes.append("alt klasör için ön denetleyici ara katmanı")
    req = entry.setdefault("requires", {})
    if facts.get("php_min") and _ver(facts["php_min"]) > _ver(req.get("php", "0")):
        req["php"] = facts["php_min"]
    if facts.get("extensions"):
        req["extensions"] = facts["extensions"]
    if facts.get("needs_composer"):
        steps.append({"run": {"argv": ["{php_bin}", "-d", "memory_limit=1G", "{composer}", "install", "--no-dev",
                                       "--optimize-autoloader", "--no-interaction", "--no-progress"],
                              "timeout": 1500}})
        notes.append("Composer bağımlılıkları kurulumda indirilir")
    if facts.get("kind") == "laravel":
        envx = facts.get("env_example") or ".env.example"
        steps.append({"copy": {"from": envx, "to": ".env"}})
        values = {"APP_ENV": "production", "APP_DEBUG": "false", "APP_URL": "{url}"}
        if facts.get("db") in ("mysql", "mariadb", ""):
            values.update({"DB_CONNECTION": "mysql", "DB_HOST": "{db_host}", "DB_PORT": "3306",
                           "DB_DATABASE": "{db_name}", "DB_USERNAME": "{db_user}", "DB_PASSWORD": "{db_pass}"})
            entry["database"] = True
        elif facts.get("db") == "sqlite":
            entry["database"] = False
            db = facts.get("sqlite_file") or ""
            if db and "/" not in db:
                # uygulama adı database/ klasörüne göre çözüyor (örnek .env'deki gibi bırak)
                steps.append({"write": {"path": "database/" + db, "content": "", "mode": "0664"}})
            else:
                rel = "database/database.sqlite"
                values["DB_DATABASE"] = "{docroot}/" + rel
                steps.append({"write": {"path": rel, "content": "", "mode": "0664"}})
        steps.append({"env": {"set": values}})
        steps.append({"run": {"argv": ["{php_bin}", "artisan", "key:generate", "--force"]}})
        steps.append({"run": {"argv": ["{php_bin}", "artisan", "migrate", "--force"], "timeout": 900}})
        steps.append({"run": {"argv": ["{php_bin}", "artisan", "storage:link"], "ignore_errors": True}})
        steps.append({"chown": True})
        notes.append("Laravel: .env, uygulama anahtarı ve veritabanı tabloları kurulumda hazırlanır")
        entry["finish"] = {"path": facts.get("wizard") or "/", "note": "Kurulum tamamlandı; ilk girişte yönetici hesabını oluşturun."}
    elif facts.get("wizard"):
        entry["finish"] = {"path": facts["wizard"], "note": "Kurulum sihirbazını tamamlayın."}
        notes.append("kurulum sihirbazı %s" % facts["wizard"])
    if facts.get("kind") == "symfony":
        notes.append("Symfony: veritabanı ayarı uygulamanın kendi kurulumunda yapılır")
    if steps:
        entry["steps"] = steps
    return entry, notes


def _ver(v):
    try:
        return tuple(int(x) for x in str(v).split(".")[:2])
    except ValueError:
        return (0, 0)
