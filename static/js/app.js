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

  // PWA
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {});
    });
  }
})();
