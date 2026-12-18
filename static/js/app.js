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

  // PWA
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {});
    });
  }
})();
