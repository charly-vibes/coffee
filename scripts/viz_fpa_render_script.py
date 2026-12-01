"""Módulo extraído de viz-fpa.py (decomposición, comportamiento idéntico)."""
import calendar  # noqa: F401
import html  # noqa: F401
import json  # noqa: F401
import re  # noqa: F401
import sys
from datetime import date, datetime  # noqa: F401
from html.parser import HTMLParser  # noqa: F401
from pathlib import Path  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fpa_config  # noqa: F401,E402
import schema_validate  # noqa: F401,E402
import site_theme  # noqa: F401,E402







_PAGE_SCRIPT_VIEWS = """  // ============ F6: vistas, tabs, top-5, export, share, readout ============
  var VIEWS = ["summary", "cost", "breakdown", "models", "gasto", "habits",
               "outlook", "energy", "data"];
  function setView(key) {
    if (VIEWS.indexOf(key) < 0) return;
    document.body.setAttribute("data-view", key);
    document.querySelectorAll(".tab").forEach(function (t) {
      if (t.getAttribute("data-view") === key) t.setAttribute("aria-current", "true");
      else t.removeAttribute("aria-current");
    });
  }
  document.querySelectorAll(".tab").forEach(function (t) {
    t.addEventListener("click", function (e) {
      // coffe-tmm.12: la navegación de vistas va por QUERY (pushState);
      // el ancla del href queda solo como fallback no-JS, así que con JS
      // activo nunca se navega el hash (coffe-tmm.7: query manda).
      e.preventDefault();
      // coffe-dqz: las vistas se alternan a todo ancho (revierte la parte
      // desktop de FPA-152); en mobile se evita el salto del ancla.
      if (window.matchMedia &&
          window.matchMedia("(max-width:599px)").matches) {
        setView(t.getAttribute("data-view"));
        // coffe-26b: el h2 de la vista entra bajo la topbar — los
        // primeros ~350px (header/topbar/banner) no cambian entre
        // vistas y el salto a scrollY=0 no da señal del cambio.
        var h = document.querySelector(
          "#" + t.getAttribute("data-view") + " > h2");
        if (h) h.scrollIntoView({ block: "start" });
      } else {
        setView(t.getAttribute("data-view"));
      }
      // coffe-tmm.12: pushState con la query — atrás/adelante restauran
      // la vista vía popstate (coffe-tmm.7: query antes del fragmento).
      syncUrl(true);
    });
  });
  // FPA-155: Mostrar todo — revela las filas extra-row de su bloque
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("button.show-all");
    if (!b) return;
    var zone = b.closest("details") || document;
    zone.querySelectorAll("tr.extra-row").forEach(function (r) { r.hidden = false; });
    b.remove();
  });
  // FPA-156: toggle skills/comandos en una sola vista
  document.querySelectorAll(".ptoggle").forEach(function (b) {
    b.addEventListener("click", function () {
      var root = b.closest("details");
      root.querySelectorAll(".ptoggle").forEach(function (x) {
        x.classList.toggle("active", x === b);
      });
      root.querySelectorAll("div[id$='-panel']").forEach(function (p) {
        p.hidden = p.id !== b.getAttribute("data-panel");
      });
    });
  });
  // FPA-169: Export CSV (tablas) / Download SVG (charts), sin librerías
  function tableToCSV(table) {
    var rows = Array.prototype.slice.call(table.querySelectorAll("tr"))
      .filter(function (tr) { return !tr.hidden; });
    return rows.map(function (tr) {
      return Array.prototype.slice.call(tr.querySelectorAll("th,td")).map(function (c) {
        var t = c.textContent.replace(/\\s+/g, " ").trim();
        return /[",\\n]/.test(t) ? '"' + t.replace(/"/g, '""') + '"' : t;
      }).join(",");
    }).join("\\n");
  }
  // coffe-tmm.10: export SVG standalone — los charts usan clases (.axis,
  // .bar, ...) estiladas por el <style> de la PÁGINA; serializar el nodo
  // pelado perdía stroke/fill/font al abrir el archivo fuera del dashboard.
  // Clonamos el SVG y embebemos las reglas del documento que matchean
  // elementos del clon, dentro de un <style> propio del SVG.
  function svgRulesFor(svg) {
    var seen = {}, vars = {}, out = [];
    Array.prototype.forEach.call(document.styleSheets, function (sheet) {
      var rules;
      try { rules = sheet.cssRules; } catch (err) { return; } // hoja CORS
      Array.prototype.forEach.call(rules, function (rule) {
        if (rule.type !== 1 || !rule.selectorText || !rule.style) return;
        var hit;
        try { hit = svg.querySelector(rule.selectorText); }
        catch (err) { return; } // selector no matcheable (p.ej. ::hover)
        // coffe-tmm.10: custom properties (--fg, --line, ...) viven en
        // :root/html — sin ellas var() no resuelve en el SVG standalone
        var rootHit = false;
        try { rootHit = svg.matches(rule.selectorText)
          || document.documentElement.matches(rule.selectorText); }
        catch (err) { /* selector ya filtrado arriba */ }
        if (rootHit) {
          for (var i = 0; i < rule.style.length; i++) {
            var prop = rule.style[i];
            if (prop.indexOf("--") === 0)
              vars[prop] = rule.style.getPropertyValue(prop);
          }
        }
        if (!hit || seen[rule.selectorText]) return;
        seen[rule.selectorText] = true;
        out.push(rule.cssText);
      });
    });
    var names = Object.keys(vars);
    if (names.length)
      out.unshift(":root {" + names.map(function (n) {
        return n + ": " + vars[n] + ";";
      }).join(" ") + "}");
    return out.join("\\n");
  }
  function svgXml(svg) {
    var clone = svg.cloneNode(true);
    var st = document.createElementNS("http://www.w3.org/2000/svg", "style");
    st.textContent = svgRulesFor(svg);
    clone.insertBefore(st, clone.firstChild);
    clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    // coffe-tmm.10: la font se hereda del body — fijarla en el clon para
    // que el texto del chart se vea igual fuera del dashboard
    clone.setAttribute("font-family", getComputedStyle(svg).fontFamily);
    return '<?xml version="1.0" encoding="UTF-8"?>\\n'
      + new XMLSerializer().serializeToString(clone);
  }
  function downloadText(name, text, mime) {
    var blob = new Blob([text], {type: mime});
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    URL.revokeObjectURL(a.href);
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("button.export-csv");
    if (b) {
      var t = b.nextElementSibling;
      while (t && t.tagName !== "TABLE") t = t.nextElementSibling;
      if (t) downloadText("fpa-tabla.csv", tableToCSV(t), "text/csv");
      return;
    }
    b = e.target.closest && e.target.closest("button.dl-svg");
    if (b) {
      var s = b.nextElementSibling;
      while (s && s.tagName !== "SVG" && s.tagName !== "svg") s = s.nextElementSibling;
      if (s) downloadText("fpa-chart.svg", svgXml(s), "image/svg+xml");
    }
  });
  // FPA-175: readout persistente del chart por tap/focus/hover
  // (re-bindable: el bridge monta waterfalls dinámicamente, D6 coffe-8nw)
  var readout = document.getElementById("wf-readout");
  function bindReadout() {
    document.querySelectorAll(".wf.chart rect[data-label], .enb-chart rect[data-label]").forEach(function (r) {
      if (r.__wfReadout) return;
      r.__wfReadout = true;
      function show() { if (readout) readout.textContent = r.getAttribute("aria-label"); }
      r.addEventListener("mouseenter", show);
      r.addEventListener("click", show);
      r.addEventListener("focus", show);
    });
  }
  bindReadout();
  // D6 (coffe-8nw): bridge con selector de mes — monta el waterfall del
  // mes elegido desde el template data-bridge-month, sin recarga.
  var bridgeSel = document.getElementById("bridge-month");
  function mountBridge() {
    var fig = document.getElementById("bridge-figure");
    if (!bridgeSel || !fig) return;
    var t = document.querySelector(
      'template[data-bridge-month="' + bridgeSel.value + '"]');
    fig.textContent = "";
    if (t && t.content) fig.appendChild(t.content.cloneNode(true));
    bindReadout();
  }
  if (bridgeSel) {
    bridgeSel.addEventListener("change", mountBridge);
    mountBridge();
  }
  // add-session-spend-report: vista Gasto diario — monta el día elegido
  // desde templates data-daily-day (pre-calculados en Python), sin recarga.
  var dailySel = document.getElementById("daily-spend-day");
  function mountDaily() {
    var fig = document.getElementById("daily-spend-figure");
    if (!dailySel || !fig) return;
    var t = document.querySelector(
      'template[data-daily-day="' + dailySel.value + '"]');
    fig.textContent = "";
    if (t && t.content) fig.appendChild(t.content.cloneNode(true));
    bindReadout();
  }
  if (dailySel) {
    dailySel.addEventListener("change", mountDaily);
    mountDaily();
  }
  // FPA-170/171: Share view — URL con periodo, vista y expansión de árbol;
  // al cargar se restaura solo con parámetros válidos (los inválidos se
  // ignoran y quedan los defaults).
  // coffe-tmm.12: sincroniza la URL con el estado actual (vista, período,
  // disclosures) en la QUERY, antes de cualquier fragmento. push=true crea
  // entrada de historial (tabs → atrás/adelante); push=false solo
  // canonicaliza (replaceState). El hash no se toca aquí: queda como
  // fallback no-JS y la canonicalización sin hash de vista ocurre al cargar.
  function syncUrl(push) {
    try {
      var u = new URL(location.href);
      var p = new URLSearchParams(u.search);
      p.set("view", document.body.getAttribute("data-view") || "summary");
      p.set("period", sel ? sel.value : "all");
      var open = [], closed = [];
      document.querySelectorAll("details[data-tree]").forEach(function (d) {
        (d.open ? open : closed).push(d.getAttribute("data-tree"));
      });
      if (open.length) p.set("open", open.join(","));
      else p.delete("open");
      if (closed.length) p.set("closed", closed.join(","));
      else p.delete("closed");
      u.search = p.toString();
      if (push) history.pushState(null, "", u);
      else history.replaceState(null, "", u);
    } catch (err) { /* sin history API: la vista igual cambia */ }
  }
  function shareUrl() {
    var p = new URLSearchParams();
    p.set("view", document.body.getAttribute("data-view") || "summary");
    p.set("period", sel ? sel.value : "all");
    var open = [], closed = [];
    document.querySelectorAll("details[data-tree]").forEach(function (d) {
      (d.open ? open : closed).push(d.getAttribute("data-tree"));
    });
    if (open.length) p.set("open", open.join(","));
    if (closed.length) p.set("closed", closed.join(","));
    // coffe-tmm.7 (CORR-002): URL API — la query va ANTES de cualquier
    // fragmento y la compartida es canónica sin hash de vista (el hash
    // de un ancla detrás de la query no llega al otro navegador).
    var u = new URL(location.href);
    u.search = p.toString();
    u.hash = "";
    return u.href;
  }
  var shareBtn = document.getElementById("share-view");
  if (shareBtn) shareBtn.addEventListener("click", function () {
    var url = shareUrl();
    function done() { shareBtn.title = "URL copiada: " + url; }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).then(done, done);
    } else { done(); }
  });
  // coffe-tmm.12: estado por query (?view=&period=&day=&open=&closed=).
  // applyQuery() es idempotente: la usa la carga inicial Y popstate
  // (atrás/adelante restauran vista, período y disclosures exactamente).
  // Parámetros inválidos se ignoran sin perder el estado (coffe-tmm.7:
  // la query manda; defaults para ausentes/inválidos).
  var defaultOpen = [];
  document.querySelectorAll("details[data-tree][open]").forEach(function (d) {
    defaultOpen.push(d.getAttribute("data-tree"));
  });
  var defaultPeriod = sel ? sel.value : "all";
  var applying = false;
  function applyQuery() {
    applying = true;
    try {
      var q;
      try { q = new URLSearchParams(location.search); } catch (err) { return; }
      var v = q.get("view");
      if (v === null) {
        // hash legado SOLO si la query no trae vista (la query manda);
        // sin hash de vista válido → default summary (spec CORR-002).
        var h = (location.hash || "").replace(/^#/, "");
        setView(VIEWS.indexOf(h) >= 0 ? h : "summary");
      } else if (VIEWS.indexOf(v) >= 0) {
        setView(v);  // FPA-171: inválidos ignorados
      } else {
        setView("summary");
      }
      // add-session-spend-report: deep-link del día (?view=gasto&day=…);
      // días inválidos se ignoran (default).
      var gd = q.get("day");
      if (gd && dailySel && dailySel.querySelector('option[value="' + gd + '"]')) {
        dailySel.value = gd;
      } else if (dailySel && dailySel.options && dailySel.options[0]) {
        dailySel.value = dailySel.options[0].value;
      }
      if (dailySel) mountDaily();
      var pd = q.get("period");
      if (pd && sel && MODEL.views[pd]) {
        sel.value = pd;
        renderView(pd);
      } else if (sel && sel.value !== defaultPeriod) {
        sel.value = defaultPeriod;
        renderView(defaultPeriod);
      }
      document.querySelectorAll("details[data-tree]").forEach(function (d) {
        var name = d.getAttribute("data-tree");
        var open = q.get("open"), closed = q.get("closed");
        var inOpen = !!open && /^[a-z0-9-]+$/.test(name)
          && open.split(",").indexOf(name) >= 0;
        var inClosed = !!closed && /^[a-z0-9-]+$/.test(name)
          && closed.split(",").indexOf(name) >= 0;
        // los no listados vuelven a su default de carga: restauración exacta
        if (inOpen) d.open = true;
        else if (inClosed) d.open = false;
        else d.open = defaultOpen.indexOf(name) >= 0;
      });
    } finally {
      applying = false;
    }
  }
  applyQuery();
  // Canonical: con JS activo la URL no lleva hash de vista (coffe-tmm.7);
  // el ancla queda en el markup para el fallback no-JS. Va DESPUÉS de
  // applyQuery: el hash legado alimenta la restauración y recién ahí se
  // canonicaliza.
  (function () {
    var h0 = (location.hash || "").replace(/^#/, "");
    if (h0 && VIEWS.indexOf(h0) >= 0) {
      var cu = new URL(location.href);
      cu.hash = "";
      history.replaceState(null, "", cu);
    }
  })();
  window.addEventListener("popstate", function () {
    // coffe-tmm.12: atrás/adelante re-aplican el estado de la query
    applyQuery();
  });
  // coffe-tmm.12: cambios de período/disclosures actualizan la URL
  // canónica con replaceState (sin entradas extra de historial). El
  // toggle va delegado en capture: renderView re-monta los <details>
  // del árbol y los listeners por-nodo se perderían.
  if (sel) sel.addEventListener("change", function () {
    if (!applying) syncUrl(false);
  });
  document.addEventListener("toggle", function () {
    if (!applying) syncUrl(false);
  }, true);
  // Exposición mínima para los tests Playwright (no es parte del UI)
  window.__fpa = { setView: setView, tableToCSV: tableToCSV, svgXml: svgXml,
                   shareUrl: shareUrl, VIEWS: VIEWS };
})();
"""
from viz_fpa_common import _link  # noqa: E402

_link(globals())
