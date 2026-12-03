# AGFO menu: hide everything under AGFO TOOLS except KEEP; reversible ({% comment "agfo-hidden" %}).
import re, sys, shutil, time, json, os
T = "/usr/local/CyberCP/baseTemplate/templates/baseTemplate/index.html"
mode = sys.argv[1] if len(sys.argv) > 1 else "apply"
s = open(T, encoding="utf-8").read()
bak = "/root/agfo-retired/index.html.before-hide-" + time.strftime("%Y%m%d-%H%M%S")
os.makedirs("/root/agfo-retired", exist_ok=True)
shutil.copy2(T, bak)
OPEN, CLOSE = '{% comment "agfo-hidden" %}', '{% endcomment %}'
# undo previous
s = re.sub(re.escape(OPEN) + r"(.*?)" + re.escape(CLOSE), lambda m: m.group(1), s, flags=re.S)
if mode == "undo":
    open(T, "w", encoding="utf-8").write(s); print("undone"); sys.exit()
KEEP = {"Package Runner", "AGFO SSH Terminal", "AGFO File Manager", "AGFO WP Control Center"}
start = s.index('<div class="section-header">AGFO TOOLS</div>')
end = s.index('<div class="section-header">', start + 10)
region = s[start:end]
hidden, kept = [], []
def wrap(m):
    a = m.group(0)
    lab = re.sub(r"<[^>]+>|\{%[^%]*%\}", "", re.search(r"<span>(.*?)</span>", a, re.S).group(1)).strip()
    lab = re.sub(r'trans\s+"([^"]+)"', r"\1", lab).strip()
    if lab in KEEP:
        kept.append(lab); return a
    hidden.append(lab); return OPEN + a + CLOSE
region = re.sub(r'<a\b[^>]*class="menu-item[^"]*"[^>]*>.*?</a>', wrap, region, flags=re.S)
# Hetzner: remote WP Control Center link
remote = sys.argv[2] if len(sys.argv) > 2 else ""
if remote and "agfo-menu:agfo-site-center-remote:start" not in region:
    blk = ('\n        <!-- agfo-menu:agfo-site-center-remote:start -->\n        <a target="_blank" rel="noopener" href="%s" class="menu-item">\n'
           '            <div class="icon-wrapper"><i class="fas fa-rocket"></i></div>\n            <span>AGFO WP Control Center</span>\n        </a>\n'
           '        <!-- agfo-menu:agfo-site-center-remote:end -->\n') % remote
    h = '<div class="section-header">AGFO TOOLS</div>'
    region = region.replace(h, h + blk, 1); kept.append("AGFO WP Control Center (Netcup)")
s = s[:start] + region + s[end:]
open(T, "w", encoding="utf-8").write(s)
print(json.dumps({"kept": kept, "hidden": hidden, "backup": bak}, ensure_ascii=False))
