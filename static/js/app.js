// Osfin — comportamiento mínimo de la interfaz (sin JS en línea por la CSP).
(function () {
  "use strict";

  // Botones "Copiar": <button data-copy="texto">
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest("[data-copy]");
    if (!btn) return;
    var text = btn.getAttribute("data-copy");
    var done = function () {
      var old = btn.textContent;
      btn.textContent = "¡Copiado!";
      setTimeout(function () { btn.textContent = old; }, 1500);
    };
    if (navigator.clipboard) {
      navigator.clipboard.writeText(text).then(done);
    } else {
      var ta = document.createElement("textarea");
      ta.value = text; document.body.appendChild(ta); ta.select();
      document.execCommand("copy"); ta.remove(); done();
    }
  });

  // Confirmaciones: <button data-confirm="¿Seguro?">
  document.addEventListener("click", function (ev) {
    var el = ev.target.closest("[data-confirm]");
    if (el && !window.confirm(el.getAttribute("data-confirm"))) {
      ev.preventDefault();
      ev.stopImmediatePropagation();
    }
  }, true);

  // CSRF para peticiones htmx
  document.addEventListener("htmx:configRequest", function (ev) {
    var m = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
    var input = document.querySelector("input[name=csrfmiddlewaretoken]");
    var token = m ? decodeURIComponent(m[1]) : (input ? input.value : "");
    if (token) ev.detail.headers["X-CSRFToken"] = token;
  });

  // Limpia el campo de registro rápido tras enviar
  document.addEventListener("htmx:afterRequest", function (ev) {
    var form = ev.detail.elt;
    if (form && form.matches && form.matches("form[data-reset]") && ev.detail.successful) form.reset();
  });

  // Mensajes flash que se ocultan solos
  setTimeout(function () {
    document.querySelectorAll("[data-autohide]").forEach(function (el) { el.remove(); });
  }, 6000);

  // Cierre por inactividad: si nadie hace nada en la página durante el tiempo de sesión,
  // se recarga y el servidor muestra el login. Así los datos no quedan en una pantalla abandonada.
  var idle = parseInt(document.body.getAttribute("data-idle-seconds") || "0", 10);
  if (idle > 0) {
    var timer;
    var arm = function () {
      clearTimeout(timer);
      timer = setTimeout(function () { window.location.reload(); }, (idle + 5) * 1000);
    };
    // Solo las peticiones al servidor cuentan como actividad (igual que en el servidor);
    // las consultas automáticas (?poll=1) no.
    document.addEventListener("htmx:afterRequest", function (ev) {
      var path = (ev.detail.pathInfo && ev.detail.pathInfo.requestPath) || "";
      if (path.indexOf("poll=1") === -1) arm();
    });
    arm();
  }

  // Cookies: aviso con aceptar / rechazar / configurar. La elección se guarda 6 meses en
  // "osfin_cookies" ("all" o "necessary"). Lo opcional (medición) solo se carga con "all".
  var COOKIE = "osfin_cookies";
  var banner = document.getElementById("cookie-banner");
  var readChoice = function () {
    var m = document.cookie.match(new RegExp("(?:^|; )" + COOKIE + "=([^;]+)"));
    return m ? m[1] : "";
  };
  var loadAnalytics = function () {
    var id = document.body.getAttribute("data-ga4");
    if (!id || window.__osfinGa) return;
    window.__osfinGa = true;
    var s = document.createElement("script");
    s.async = true;
    s.src = "https://www.googletagmanager.com/gtag/js?id=" + encodeURIComponent(id);
    document.head.appendChild(s);
    window.dataLayer = window.dataLayer || [];
    window.gtag = function () { window.dataLayer.push(arguments); };
    window.gtag("js", new Date());
    window.gtag("config", id, { anonymize_ip: true });
  };
  var removeAnalyticsCookies = function () {
    var host = location.hostname.replace(/^www\./, "");
    document.cookie.split("; ").forEach(function (c) {
      var name = c.split("=")[0];
      if (name === "_ga" || name.indexOf("_ga_") === 0 || name === "_gid") {
        ["", "; domain=" + host, "; domain=." + host].forEach(function (d) {
          document.cookie = name + "=; Max-Age=0; path=/" + d;
        });
      }
    });
  };
  var saveChoice = function (value) {
    var secure = location.protocol === "https:" ? "; Secure" : "";
    document.cookie = COOKIE + "=" + value + "; Max-Age=" + 60 * 60 * 24 * 180 + "; path=/; SameSite=Lax" + secure;
    if (banner) banner.classList.add("hidden");
    if (value === "all") { loadAnalytics(); } else if (window.__osfinGa) { removeAnalyticsCookies(); location.reload(); }
    else { removeAnalyticsCookies(); }
  };
  var openBanner = function (withOptions) {
    if (!banner) return;
    banner.classList.remove("hidden");
    var check = document.getElementById("cookie-analytics");
    if (check) check.checked = readChoice() === "all";
    if (withOptions) {
      document.getElementById("cookie-options").classList.remove("hidden");
      banner.querySelector("[data-cookie-save]").classList.remove("hidden");
      banner.querySelector("[data-cookie-configure]").classList.add("hidden");
    }
  };
  document.addEventListener("click", function (ev) {
    var t = ev.target;
    var choice = t.closest("[data-cookie-choice]");
    if (choice) return saveChoice(choice.getAttribute("data-cookie-choice"));
    if (t.closest("[data-cookie-configure]")) return openBanner(true);
    if (t.closest("[data-cookie-save]")) {
      return saveChoice(document.getElementById("cookie-analytics").checked ? "all" : "necessary");
    }
    if (t.closest("[data-cookie-settings]")) return openBanner(true);
  });
  var current = readChoice();
  if (current === "all") loadAnalytics();
  else if (!current) openBanner(false);

  // PWA
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {});
    });
  }
})();
