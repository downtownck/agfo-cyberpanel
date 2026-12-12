// AGFO İşler: Görevler ekranından Pano'ya geçiş bağlantısı (sol menünün başına eklenir).
(function () {
  "use strict";
  function add() {
    if (document.getElementById("agfo-pano-link")) return;
    var list = document.querySelector(".menu-list.other-menu-items");
    var a;
    if (list && list.firstElementChild) {
      var li = list.firstElementChild.cloneNode(true);
      li.id = "agfo-pano-link";
      a = li.querySelector("a") || li;
      a.setAttribute("href", "/pano/");
      a.classList.remove("router-link-active", "router-link-exact-active");
      var icon = a.querySelector(".menu-item-icon");
      var label = Array.prototype.filter.call(a.childNodes, function (n) { return n !== icon; });
      label.forEach(function (n) { a.removeChild(n); });
      if (icon) icon.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/></svg>';
      a.appendChild(document.createTextNode("Pano"));
      a.addEventListener("click", function (e) { e.preventDefault(); e.stopPropagation(); location.href = "/pano/"; }, true);
      list.insertBefore(li, list.firstElementChild);
      var f = document.getElementById("agfo-pano-float"); if (f) f.remove();
    } else if (!document.getElementById("agfo-pano-float") && document.querySelector(".app-container, .menu-container")) {
      a = document.createElement("a");
      a.id = "agfo-pano-float"; a.href = "/pano/"; a.textContent = "Pano";
      document.body.appendChild(a);
    }
  }
  new MutationObserver(add).observe(document.documentElement, { childList: true, subtree: true });
  document.addEventListener("DOMContentLoaded", add);
})();
