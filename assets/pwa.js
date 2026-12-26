// Instalacja Lewo jako aplikacji (PWA) i zachęta do zakładki. Pasek pokazujemy dopiero, gdy ktoś czyta dłużej:
// od drugiej odsłony albo po 40 s. Zamknięcie pasek ukrywa na 30 dni.
(function () {
  var KEY = "lewo-install", NOW = Date.now(), DAY = 864e5;
  var deferred = null;
  function get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
  function track(name, props) { try { window.plausible && window.plausible(name, props ? { props: props } : undefined); } catch (e) {} }

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () { navigator.serviceWorker.register("/sw.js").catch(function () {}); });
  }
  var standalone = window.matchMedia && matchMedia("(display-mode: standalone)").matches || navigator.standalone;
  var views = (parseInt(get("lewo-views") || "0", 10) || 0) + 1;
  set("lewo-views", String(views));
  if (standalone) { track("Aplikacja: uruchomienie"); return; }

  var ua = navigator.userAgent;
  var ios = /iPhone|iPad|iPod/.test(ua) && !/CriOS|FxiOS/.test(ua);
  var mac = /Mac/.test(navigator.platform || ua);
  var mobile = /Android|iPhone|iPad|iPod/.test(ua);

  function bar(html, onAccept) {
    if (document.querySelector(".inst")) return;
    var d = document.createElement("div");
    d.className = "inst";
    d.setAttribute("role", "region");
    d.setAttribute("aria-label", "Lewo jako aplikacja");
    d.innerHTML = '<div class="inst-t">' + html + '</div><div class="inst-a">' +
      (onAccept ? '<button type="button" class="btn" data-ok>Zainstaluj</button>' : "") +
      '<button type="button" class="btn ghost" data-no aria-label="Zamknij">Nie teraz</button></div>';
    document.body.appendChild(d);
    if (onAccept) d.querySelector("[data-ok]").addEventListener("click", onAccept);
    d.querySelector("[data-no]").addEventListener("click", function () { set(KEY, String(NOW)); d.remove(); track("Instalacja: odrzucona"); });
    track("Instalacja: pasek");
  }
  function promptInstall() {
    if (!deferred) return;
    deferred.prompt();
    deferred.userChoice.then(function (c) {
      track(c.outcome === "accepted" ? "Instalacja: tak" : "Instalacja: nie");
      deferred = null;
      var b = document.querySelector(".inst"); if (b) b.remove();
    });
  }
  var snoozed = +get(KEY) && NOW - +get(KEY) < 30 * DAY;

  window.addEventListener("beforeinstallprompt", function (e) {
    e.preventDefault();
    deferred = e;
    document.querySelectorAll("[data-install]").forEach(function (b) { b.hidden = false; b.onclick = promptInstall; });
  });
  window.addEventListener("appinstalled", function () { track("Instalacja: zainstalowana"); });

  function offer() {
    if (snoozed || document.querySelector("dialog[open]")) return;
    if (deferred) {
      bar("<b>Lewo jako aplikacja</b> – otwieraj ustawy jednym kliknięciem, także bez internetu (strony, które już czytałeś).", promptInstall);
    } else if (ios) {
      bar("<b>Dodaj Lewo do ekranu początkowego:</b> stuknij <b>Udostępnij</b> ⎋ i wybierz <b>Do ekranu początkowego</b>.");
    } else if (!mobile) {
      bar("<b>Wrócisz tu jeszcze?</b> Dodaj Lewo do zakładek: <kbd>" + (mac ? "⌘" : "Ctrl") + "</kbd> + <kbd>D</kbd>. " +
          'Nowe zmiany w ustawach pokazujemy codziennie.');
    }
  }
  if (views >= 2) setTimeout(offer, 4000); else setTimeout(offer, 40000);
})();
