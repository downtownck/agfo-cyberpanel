#!/usr/bin/env python3
"""cmxpanel.com: writes public/index.html (en) and public/tr/index.html (tr)."""
import json, pathlib, shutil
HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "public"
COL = ["#f0b400", "#1769e0", "#d43d2a", "#14875a", "#7a4fc9", "#e0701a"]
T = {
"en": dict(title="CMX Panel: domains, mail and websites in one panel",
  desc="CMX Panel is a set of server tools for managing domains, mail, websites, backups, security and files from one place.",
  other="Türkçe", otherurl="/tr/", otherlang="tr", contact="Contact", pick="Choose a socket",
  h1="Everything a domain needs, plugged into one panel",
  lead="CMX Panel is a set of server tools we build ourselves and run on our own servers.",
  ports=[("Domains","Add a domain and edit its records. Both name servers update on their own."),
   ("Mail","Keep mailboxes on our own server and choose an outgoing service for each domain."),
   ("Websites","Install WordPress and update plugins across every site at once."),
   ("Backups","Copies are stored away from the server they protect."),
   ("Security","Attack traffic is blocked and files are checked for malware."),
   ("Files","Open, edit and move server files in the browser.")],
  mh="Email from cmxpanel.com",
  mp=["We write to people who have contacted us or already work with us, and our website sends automatic notices.",
      "We don’t send newsletters, advertising or bulk mail, and we don’t buy or share address lists. To stop hearing from us, reply to any message and say so."],
  ph="Privacy",
  pp=["This website sets no cookies and uses no analytics. Our server keeps ordinary access logs, which include IP addresses, to keep the site secure.",
      "If you email us, we use your address and message only to answer you. Write to us to have them deleted."],
  ch="Write to us", ),
"tr": dict(title="CMX Panel: alan adı, posta ve web siteleri tek panelde",
  desc="CMX Panel; alan adı, posta, web sitesi, yedek, güvenlik ve dosyaları tek yerden yöneten sunucu araçlarıdır.",
  other="English", otherurl="/", otherlang="en", contact="İletişim", pick="Bir giriş seçin",
  h1="Bir alan adına gereken her şey tek panele bağlı",
  lead="CMX Panel, kendi geliştirdiğimiz ve kendi sunucularımızda kullandığımız sunucu araçlarıdır.",
  ports=[("Alan adları","Alan adı ekleyin, kayıtlarını düzenleyin. İki ad sunucusu kendiliğinden güncellenir."),
   ("Posta","Posta kutuları kendi sunucumuzda durur. Giden posta servisi her alan adı için ayrı seçilir."),
   ("Siteler","WordPress kurun, eklentileri bütün sitelerde birlikte güncelleyin."),
   ("Yedekler","Yedekler, korudukları sunucudan ayrı bir yerde saklanır."),
   ("Güvenlik","Saldırı trafiği engellenir, dosyalar zararlı yazılıma karşı taranır."),
   ("Dosyalar","Sunucudaki dosyaları tarayıcıda açın, düzenleyin, taşıyın.")],
  mh="cmxpanel.com’dan gelen postalar",
  mp=["Bize yazan veya birlikte çalıştığımız kişilere yazarız. Sitemiz de otomatik bildirimler gönderir.",
      "Bülten, reklam veya toplu posta göndermeyiz; adres listesi satın almaz ve paylaşmayız. Bizden posta almak istemiyorsanız herhangi bir iletimize yanıt yazmanız yeterlidir."],
  ph="Gizlilik",
  pp=["Bu site çerez kullanmaz ve ziyaretçi ölçümü yapmaz. Sunucumuz, sitenin güvenliği için IP adreslerini de içeren olağan erişim kayıtlarını tutar.",
      "Bize yazarsanız adresinizi ve iletinizi yalnız size yanıt vermek için kullanırız. Silinmesini isterseniz bize yazın."],
  ch="Bize yazın"),
}
CSS = """
@font-face{font-family:Archivo;src:url(/fonts/archivo-latin-wdth-normal.woff2) format("woff2");font-weight:100 900;font-stretch:62% 125%;font-display:swap}
@font-face{font-family:Archivo;src:url(/fonts/archivo-latin-ext-wdth-normal.woff2) format("woff2");font-weight:100 900;font-stretch:62% 125%;font-display:swap;unicode-range:U+0100-02BA,U+1E00-1E9F,U+20A0-20C0}
*{box-sizing:border-box}
body{margin:0;background:#fff;color:#10243a;font:400 18px/1.6 Archivo,Arial,sans-serif}
a{color:inherit;text-decoration:none}
a:hover{color:#1769e0}
:focus-visible{outline:3px solid #1769e0;outline-offset:4px}
.w{max-width:1120px;margin:0 auto;padding:0 28px}
header .w{display:flex;gap:28px;align-items:center;padding-top:26px;padding-bottom:26px}
.logo{margin-right:auto;font-weight:800;font-stretch:120%;font-size:21px}
h1{margin:44px 0 18px;max-width:17ch;font-size:clamp(38px,6.1vw,76px);line-height:1.02;font-weight:750;font-stretch:112%;letter-spacing:-.025em;text-wrap:balance}
.lead{margin:0;max-width:46ch;font-size:21px;line-height:1.5}
.rack{position:relative;margin-top:52px}
.plate{display:grid;grid-template-columns:repeat(6,1fr);background:#d5dde4;border-radius:8px;padding:26px 34px 30px;position:relative}
.plate:before,.plate:after{content:"";position:absolute;top:50%;width:10px;height:22px;margin-top:-11px;border-radius:5px;background:#fff}
.plate:before{left:12px}.plate:after{right:12px}
.port{border:0;background:none;padding:0 2px;font:inherit;color:inherit;font-size:17px;font-weight:600;cursor:pointer;display:grid;gap:12px;justify-items:center}
.jack{width:56px;height:46px;border-radius:5px;background:#10243a;display:block;position:relative;z-index:2}
.jack:after{content:"";position:absolute;left:13px;right:13px;top:11px;bottom:-9px;border-radius:4px;background:var(--c)}
.port[aria-pressed=true] .jack{box-shadow:0 0 0 4px #fff}
.lb{position:relative;z-index:3;background:#d5dde4;border-radius:4px;padding:0 6px}
.jack,.lb{justify-self:center}
svg.c{z-index:1;position:absolute;inset:0;width:100%;height:100%;pointer-events:none;overflow:visible}
svg.c path{fill:none;stroke-width:7;stroke-linecap:round;transition:stroke-width .2s}
svg.c path.on{stroke-width:13}
.hang{height:170px}
.dom{position:relative;z-index:0;width:max-content;margin:0 auto;background:#10243a;color:#fff;border-radius:8px;padding:15px 34px;font-size:20px;font-weight:650;font-stretch:108%}
.say{min-height:112px;margin:30px auto 0;max-width:40ch;text-align:center;font-size:23px;line-height:1.4;font-weight:500}
.nojs{display:none}
.notes{margin-top:72px;background:#eef2f5}
.notes .w{display:grid;grid-template-columns:1fr 1fr;gap:64px;padding-top:72px;padding-bottom:72px}
h2{margin:0 0 14px;font-size:28px;line-height:1.2;font-weight:700;font-stretch:108%;letter-spacing:-.01em}
.notes p{margin:0 0 14px;max-width:56ch}
footer .w{padding-top:72px;padding-bottom:88px}
footer a{font-size:clamp(26px,4.6vw,52px);font-weight:700;font-stretch:108%;letter-spacing:-.02em;overflow-wrap:anywhere}
@media(prefers-reduced-motion:no-preference){svg.c path{stroke-dasharray:1;animation:plug 1.1s cubic-bezier(.3,.7,.2,1) backwards}@keyframes plug{from{stroke-dashoffset:1}to{stroke-dashoffset:0}}}
@media(max-width:760px){.w{padding-left:20px;padding-right:20px}h1{margin-top:20px}.rack{margin-top:38px}
.plate{grid-template-columns:repeat(3,1fr);row-gap:32px;padding:24px 22px}.plate:before,.plate:after{display:none}
.port{font-size:15px}.hang{height:110px}.say{font-size:20px}svg.c path{stroke-width:5}svg.c path.on{stroke-width:9}
.notes .w{grid-template-columns:1fr;gap:44px;padding-top:56px;padding-bottom:56px}}
"""
JS = """
(function(){var r=document.querySelector('.rack'),s=r.querySelector('svg'),d=r.querySelector('.dom'),say=document.querySelector('.say'),p=[].slice.call(r.querySelectorAll('.port')),N='http://www.w3.org/2000/svg';
var L=p.map(function(b,i){var e=document.createElementNS(N,'path');e.setAttribute('pathLength',1);e.setAttribute('stroke',b.dataset.c);e.style.animationDelay=i*.12+'s';s.appendChild(e);return e});
function draw(){var R=r.getBoundingClientRect(),D=d.getBoundingClientRect();p.forEach(function(b,i){var J=b.querySelector('.jack').getBoundingClientRect(),x=J.left-R.left+J.width/2,y=J.bottom-R.top+6,tx=D.left-R.left+D.width*(i+1)/7,ty=D.top-R.top+2,h=(ty-y)*.62;
L[i].setAttribute('d','M'+x+' '+y+'C'+x+' '+(y+h)+' '+tx+' '+(ty-h)+' '+tx+' '+ty)})}
function pick(i){p.forEach(function(b,k){b.setAttribute('aria-pressed',k===i);L[k].classList.toggle('on',k===i)});say.textContent=p[i].dataset.t}
p.forEach(function(b,i){b.addEventListener('click',function(){pick(i)})});draw();pick(0);addEventListener('resize',draw);if(document.fonts)document.fonts.ready.then(draw)})();
"""
def page(lang):
    t = T[lang]; ps = lambda a: "".join(f"<p>{x}</p>" for x in a)
    ports = "".join(f'<button class="port" type="button" aria-pressed="false" data-c="{c}" data-t="{d}" style="--c:{c}"><span class="lb">{n}</span><span class="jack"></span></button>' for (n,d),c in zip(t["ports"],COL))
    url = "https://cmxpanel.com" + ("/" if lang=="en" else "/tr/")
    nojs = "".join(f"<p><b>{n}</b><br>{d}</p>" for n,d in t["ports"])
    return f"""<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{t['title']}</title><meta name="description" content="{t['desc']}">
<link rel="canonical" href="{url}"><link rel="alternate" hreflang="en" href="https://cmxpanel.com/"><link rel="alternate" hreflang="tr" href="https://cmxpanel.com/tr/">
<meta property="og:title" content="{t['title']}"><meta property="og:description" content="{t['desc']}"><meta property="og:url" content="{url}">
<link rel="icon" type="image/svg+xml" href="/favicon.svg"><style>{CSS}</style></head><body>
<header><div class="w"><a class="logo" href="{'/' if lang=='en' else '/tr/'}">CMX Panel</a><a href="#contact">{t['contact']}</a><a href="{t['otherurl']}" lang="{t['otherlang']}" hreflang="{t['otherlang']}">{t['other']}</a></div></header>
<main><div class="w"><h1>{t['h1']}</h1><p class="lead">{t['lead']}</p>
<div class="rack"><div class="plate" role="group" aria-label="{t['pick']}">{ports}</div><div class="hang"></div><div class="dom">cmxpanel.com</div><svg class="c" aria-hidden="true"></svg></div>
<p class="say" aria-live="polite"></p><noscript>{nojs}</noscript></div>
<div class="notes"><div class="w"><section id="email"><h2>{t['mh']}</h2>{ps(t['mp'])}</section><section id="privacy"><h2>{t['ph']}</h2>{ps(t['pp'])}</section></div></div></main>
<footer id="contact"><div class="w"><h2>{t['ch']}</h2><a href="mailto:info@cmxpanel.com">info@cmxpanel.com</a></div></footer>
<script>{JS}</script></body></html>
"""
OUT.mkdir(exist_ok=True); (OUT/"tr").mkdir(exist_ok=True)
(OUT/"index.html").write_text(page("en"),encoding="utf-8"); (OUT/"tr/index.html").write_text(page("tr"),encoding="utf-8")
(OUT/"favicon.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="6" fill="#10243a"/><path d="M8 4v10c0 8 8 4 8 14M16 4v24M24 4v10c0 8-8 4-8 14" fill="none" stroke="#f0b400" stroke-width="4"/></svg>')
(OUT/"robots.txt").write_text("User-agent: *\nAllow: /\n")
(OUT/"fonts").mkdir(exist_ok=True)
for f in (HERE/"fonts").iterdir(): shutil.copy(f, OUT/"fonts"/f.name)
