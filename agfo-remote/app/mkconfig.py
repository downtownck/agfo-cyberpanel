# -*- coding: utf-8 -*-
"""AGFO Remote: AGFO ayarlarini ve MeshCentral config.json dosyasini yazar.

Yeniden kurulumda mevcut degerler korunur: giris anahtari (loginKey),
izinli IP'ler ve MeshCentral'a elle eklenmis diger anahtarlar.
Yalnizca Python 3.8+ standart kutuphanesi.
"""
import json
import os
import secrets
import string
import sys

ALNUM = string.ascii_letters + string.digits


def new_key():
    return "".join(secrets.choice(ALNUM) for _ in range(40))


def load(path):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save(path, data, mode):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def main():
    agfo_path, mc_path, host, port, cert, key, gate_path, gate_port = sys.argv[1:9]
    allow = os.environ.get("AGFO_RMT_ALLOW_IPS", "")
    port = int(port)
    gate_port = int(gate_port)

    cfg = load(agfo_path)
    cfg["port"] = port
    cfg["host"] = host
    cfg["public_url"] = os.environ.get("AGFO_RMT_PUBLIC_URL") or "https://%s:%d/" % (host, port)
    cfg["tls"] = {"cert": cert, "key": key}
    auth = cfg.setdefault("auth", {})
    tok = auth.get("login_token")
    if not isinstance(tok, str) or len(tok) < 32 or not tok.isalnum():
        auth["login_token"] = new_key()  # MeshCentral loginKey: yalnizca harf/rakam
    auth["token_login"] = True
    auth["token_param"] = "key"
    if allow:
        cfg["allow_ips"] = [x.strip() for x in allow.split(",") if x.strip()]
    cfg.setdefault("allow_ips", [])
    # giris gecidi: menulerdeki sabit token -> her tiklamada tek kullanimlik MeshCentral jetonu
    gate = cfg.setdefault("gate", {})
    gate["port"] = gate_port
    gate["public_url"] = "https://%s:%d/" % (host, gate_port)
    gt = gate.get("token")
    if not isinstance(gt, str) or len(gt) < 32 or not gt.isalnum():
        gate["token"] = new_key() + new_key()[:8]
    gate["user"] = os.environ.get("AGFO_RMT_GATE_USER") or gate.get("user") or "admin"
    ck = gate.get("cookie_key")
    if not isinstance(ck, str) or len(ck) != 160:
        gate["cookie_key"] = secrets.token_hex(80)  # MeshCentral loginCookieEncryptionKey: 80 bayt
    # e-posta dogrulamasi: kodun gidecegi adres ve SMTP (varsayilan: sunucudaki yerel Postfix)
    cfg["admin_email"] = os.environ.get("AGFO_RMT_ADMIN_EMAIL") or cfg.get("admin_email") or "ckara@agfocert.com"
    smtp = cfg.setdefault("smtp", {})
    for k, env, default in (("host", "AGFO_RMT_SMTP_HOST", "127.0.0.1"), ("port", "AGFO_RMT_SMTP_PORT", "25"),
                            ("from", "AGFO_RMT_SMTP_FROM", "AGFO Remote <noreply@agfocert.net>"),
                            ("user", "AGFO_RMT_SMTP_USER", ""), ("pass", "AGFO_RMT_SMTP_PASS", ""),
                            ("tls", "AGFO_RMT_SMTP_TLS", "0")):
        if os.environ.get(env) is not None:
            smtp[k] = os.environ[env]
        smtp.setdefault(k, default)
    sec = cfg.setdefault("security", {})
    sec.setdefault("mode", "off")  # off | email | app  (Ayarlar ekranindan secilir)
    if sec["mode"] not in ("off", "email", "app"):
        sec["mode"] = "off"
    try:
        sec["remember_days"] = max(0, min(30, int(sec.get("remember_days", 1))))
    except (TypeError, ValueError):
        sec["remember_days"] = 1
    # Domain Center icinde acilis: agfo.net.tr alt alan adi (OpenLiteSpeed vekili)
    eh = os.environ.get("AGFO_RMT_EMBED_HOST")
    if eh is not None:
        cfg["embed_host"] = eh.strip()
    cfg.setdefault("embed_host", "")
    # AGFO Panel icinde acilis: panelle ayni alan adinda ikinci alt alan adi
    for k, env in (("panel_host", "AGFO_RMT_PANEL_HOST"), ("panel_origin", "AGFO_RMT_PANEL_ORIGIN")):
        if os.environ.get(env) is not None:
            cfg[k] = os.environ[env].strip().rstrip("/")
        cfg.setdefault(k, "")
    cfg["hub_port"] = int(os.environ.get("AGFO_RMT_HUB_PORT") or cfg.get("hub_port") or 18132)
    cfg["hub_direct_port"] = int(os.environ.get("AGFO_RMT_HUB_DIRECT_PORT") or cfg.get("hub_direct_port") or 8833)
    cfg["relay_port"] = int(os.environ.get("AGFO_RMT_RELAY_PORT") or cfg.get("relay_port") or 18131)
    # Matrix (Continuwuity): mesajlasma altyapisi; sunucu adi = embed_host, yalnizca 127.0.0.1'de dinler
    mx = cfg.setdefault("matrix", {})
    mx["port"] = int(os.environ.get("AGFO_RMT_MX_PORT") or mx.get("port") or 18133)
    mx.setdefault("server_name", cfg["embed_host"])  # bir kez belirlenir; sonradan degismez
    if not mx.get("reg_token"):
        mx["reg_token"] = secrets.token_urlsafe(32)
    if not mx.get("secret"):
        mx["secret"] = secrets.token_hex(32)
    # Jitsi Meet (gorusme/toplanti): ayri alt alan adi, Docker ile, web yalnizca 127.0.0.1'de
    mt = cfg.setdefault("meet", {})
    eh0 = cfg["embed_host"]
    mt.setdefault("host", os.environ.get("AGFO_RMT_MEET_HOST") or (("meet." + eh0.split(".", 1)[1]) if eh0.count(".") >= 2 else ""))
    mt["web_port"] = int(os.environ.get("AGFO_RMT_MEET_PORT") or mt.get("web_port") or 18140)
    mt.setdefault("app_id", "agfo")
    if not mt.get("secret"):
        mt["secret"] = secrets.token_hex(32)
    pw = mt.setdefault("passwords", {})
    for k in ("JICOFO_AUTH_PASSWORD", "JVB_AUTH_PASSWORD", "JIGASI_XMPP_PASSWORD", "JIGASI_TRANSCRIBER_PASSWORD", "JIBRI_RECORDER_PASSWORD", "JIBRI_XMPP_PASSWORD"):
        if not pw.get(k):
            pw[k] = secrets.token_hex(16)
    # Vikunja (is takibi / proje yonetimi): ayri alt alan adi, Docker ile, yalnizca 127.0.0.1'de
    tk = cfg.setdefault("tasks", {})
    tk.setdefault("host", os.environ.get("AGFO_RMT_TASKS_HOST") or (("is." + eh0.split(".", 1)[1]) if eh0.count(".") >= 2 else ""))
    tk["port"] = int(os.environ.get("AGFO_RMT_TASKS_PORT") or tk.get("port") or 18144)
    if not tk.get("secret"):
        tk["secret"] = secrets.token_hex(32)
    if not tk.get("ics_secret"):
        tk["ics_secret"] = secrets.token_urlsafe(24)
    tk.setdefault("admin_user", os.environ.get("AGFO_RMT_TASKS_ADMIN") or "cemal")
    tk.setdefault("admin_email", os.environ.get("AGFO_RMT_TASKS_EMAIL") or cfg.get("admin_email") or "")
    save(agfo_path, cfg, 0o600)
    base = os.path.dirname(os.path.dirname(agfo_path))
    if mx["server_name"]:
        os.makedirs(os.path.join(base, "matrix"), exist_ok=True)
        toml = "\n".join([
            "# AGFO Remote tarafindan uretilir; elle degistirmeyin (her kurulumda yeniden yazilir)",
            "[global]",
            'server_name = "%s"' % mx["server_name"],
            'address = ["127.0.0.1"]',
            "port = %d" % mx["port"],
            'database_path = "/var/lib/agfo-remote-matrix"',
            "allow_federation = false",
            "allow_registration = true",
            'registration_token = "%s"' % mx["reg_token"],
            "allow_guest_registration = false",
            'new_user_displayname_suffix = ""',
            "trusted_servers = []",
            "max_request_size = 52428800",
            "",
            "[global.well_known]",
            'client = "https://%s"' % mx["server_name"],
            "",
        ])
        tp = os.path.join(base, "matrix", "continuwuity.toml")
        with open(tp + ".tmp", "w") as fh:
            fh.write(toml)
        os.chmod(tp + ".tmp", 0o600)
        os.replace(tp + ".tmp", tp)
    save(gate_path, {
        "port": gate_port,
        "bind": "0.0.0.0",
        "cert": os.path.join(os.path.dirname(mc_path), "webserver-cert-public.crt"),
        "key": os.path.join(os.path.dirname(mc_path), "webserver-cert-private.key"),
        "token": gate["token"],
        "cookie_key": gate["cookie_key"],
        "login_key": auth["login_token"],
        "user": "user//" + gate["user"].lower(),
        "mesh_url": cfg["public_url"],
        "public_url": gate["public_url"],
        "embed_host": cfg["embed_host"],
        "panel_host": cfg["panel_host"],
        "panel_origin": cfg["panel_origin"],
        "panel_deny": [str(x) for x in load("/etc/agfo/ts-gate.json").get("deny", [])],  # sunucularin kendi Tailscale adresleri
        "mesh_url_embed": ("https://%s/" % cfg["embed_host"]) if cfg["embed_host"] else "",
        "mesh_port": port,
        "hub_port": int(os.environ.get("AGFO_RMT_HUB_PORT") or cfg.get("hub_port") or 18132),
        "hub_direct_port": int(os.environ.get("AGFO_RMT_HUB_DIRECT_PORT") or cfg.get("hub_direct_port") or 8833),
        "client_dir": "/opt/agfo-remote/client",
        "mesh_servername": host,
        "relay_port": int(os.environ.get("AGFO_RMT_RELAY_PORT") or cfg.get("relay_port") or 18131),
        "mx_port": mx["port"],
        "mx_server": mx["server_name"],
        "mx_reg_token": mx["reg_token"],
        "mx_secret": mx["secret"],
        "meet_url": ("https://%s" % mt["host"]) if mt["host"] else "",
        "meet_app": mt["app_id"],
        "meet_secret": mt["secret"],
        "meet_ok_file": os.path.join(os.path.dirname(gate_path), "meet-ok"),  # hub (agfo-remote kullanicisi) okuyabilsin
        "tasks_url": ("https://%s" % tk["host"]) if tk["host"] else "",
        "tasks_ok_file": os.path.join(os.path.dirname(gate_path), "tasks-ok"),
        "allow_ips": cfg["allow_ips"],
        "admin_email": cfg["admin_email"],
        "security": sec,
        "smtp": smtp,
        "pending": os.path.join(os.path.dirname(gate_path), "pending.json"),
        "status": os.path.join(os.path.dirname(gate_path), "status.json"),
        "mc_dir": os.path.dirname(os.path.dirname(mc_path)),
    }, 0o600)

    mc = load(mc_path)
    mc["$schema"] = "https://raw.githubusercontent.com/Ylianst/MeshCentral/master/meshcentral-config-schema.json"
    st = mc.setdefault("settings", {})
    st.update({
        "cert": host,
        "port": port,
        "exactPorts": True,
        "redirPort": 0,
        "mpsPort": 0,
        "WANonly": True,
        "selfUpdate": False,
        "allowFraming": False,
        "agentPong": 300,
        "npmPath": "/opt/agfo-remote/node/bin/npm",
        "cookieIpCheck": True,
        "loginCookieEncryptionKey": gate["cookie_key"],
    })
    if cfg["embed_host"]:
        st["allowedFramingOrigins"] = ",".join(["https://agfo.net.tr"] + ([cfg["panel_origin"]] if cfg["panel_origin"] else []))
        st["trustedProxy"] = "127.0.0.1"
        mc.setdefault("domains", {}).setdefault("", {})["allowedOrigin"] = [host, cfg["embed_host"]] + ([cfg["panel_host"]] if cfg["panel_host"] else [])
    else:
        st.pop("allowedFramingOrigins", None)
        st.pop("trustedProxy", None)
        mc.get("domains", {}).get("", {}).pop("allowedOrigin", None)
    st.setdefault("autoBackup", {"backupIntervalHours": 24, "keepLastDaysBackup": 14,
                                 "backupPath": "/opt/agfo-remote/mc/meshcentral-backups"})
    if cfg["allow_ips"]:
        st["userAllowedIP"] = ",".join(cfg["allow_ips"])
    else:
        st.pop("userAllowedIP", None)

    if smtp.get("host"):
        m = {"host": smtp["host"], "port": int(smtp.get("port") or 25), "from": smtp.get("from") or "noreply@agfocert.net",
             "tls": str(smtp.get("tls")) in ("1", "true", "True", "yes"), "tlscertcheck": False}
        if smtp.get("user"):
            m["user"] = smtp["user"]
            m["pass"] = smtp.get("pass", "")
        mc["smtp"] = m
    else:
        mc.pop("smtp", None)

    domains = mc.setdefault("domains", {})
    d = domains.setdefault("", {})
    d.update({
        "title": "AGFO",
        "title2": "Remote",
        "newAccounts": False,
        "loginKey": [auth["login_token"]],
        "userSessionIdleTimeout": 60,
        "desktopPrivacyBarText": "AGFO Remote - uzaktan oturum acik",
        "twoFactorCookieDurationDays": sec["remember_days"],
        "agentInviteCodes": True,
    })
    pr = d.setdefault("passwordRequirements", {})
    # dogrulama yontemi Ayarlar ekranindan: off (kapali) | email (e-posta kodu) | app (dogrulama uygulamasi)
    mode = sec["mode"]
    pr.update({"min": 12, "force2factor": False, "email2factor": mode == "email", "otp2factor": mode == "app",
               "backupcode2factor": False, "sms2factor": False, "msg2factor": False,
               "duo2factor": False, "push2factor": False, "lock2factor": mode != "app"})
    if mode == "off":
        st["no2factorauth"] = True
    else:
        st.pop("no2factorauth", None)
    ac = d.setdefault("agentCustomization", {})
    ac.update({
        "displayName": "AGFO Remote Agent",
        "description": "AGFO uzaktan yonetim ajani",
        "companyName": "AGFO",
        "serviceName": "AGFORemoteAgent",
        "fileName": "agforemote",
    })
    save(mc_path, mc, 0o600)
    print(cfg["public_url"])


if __name__ == "__main__":
    main()
