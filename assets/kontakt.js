// Uwagi od użytkowników: okno z formularzem, wysyłka do /api/feedback (zakłada publiczne zgłoszenie na GitHubie).
// Gdy funkcja nie działa, okno daje gotowe zgłoszenie na GitHubie albo e-mail. Dane kontaktowe: div.kontakt.
(function () {
  var box = document.querySelector(".kontakt");
  var GH = (box && box.getAttribute("data-github")) || "https://github.com/yasiupl/lewo";
  var MAIL = (box && box.getAttribute("data-email")) || "";
  var KINDS = [["blad-tekstu", "Błąd w tekście ustawy"], ["blad-strony", "Błąd na stronie"], ["pomysl", "Pomysł lub brak"], ["inne", "Inne"]];
  var dlg, quote = "", opened = 0;

  function track(name, props) { try { window.plausible && window.plausible(name, props ? { props: props } : undefined); } catch (e) {} }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function issueUrl(kind, msg) {
    var body = msg + (quote ? "\n\n> " + quote.replace(/\n/g, "\n> ") : "") + "\n\nStrona: " + location.href;
    return GH + "/issues/new?labels=feedback&title=" + encodeURIComponent("[" + kind + "] " + msg.slice(0, 70)) +
      "&body=" + encodeURIComponent(body);
  }

  function build() {
    dlg = document.createElement("dialog");
    dlg.className = "fb";
    dlg.setAttribute("aria-labelledby", "fb-h");
    dlg.innerHTML =
      '<form method="dialog" class="fb-form">' +
      '<h2 id="fb-h">Co poprawić albo dodać?</h2>' +
      '<p class="note">Zgłoszenie będzie publiczne na GitHubie (' + esc(GH.replace(/^https?:\/\//, "")) + '/issues). Nie wpisuj danych osobowych.</p>' +
      '<label>Rodzaj <select name="kind">' + KINDS.map(function (k) { return '<option value="' + k[0] + '">' + k[1] + "</option>"; }).join("") + "</select></label>" +
      '<blockquote class="fb-q" hidden></blockquote>' +
      '<label>Wiadomość <textarea name="msg" rows="6" minlength="10" maxlength="4000" required ' +
      'placeholder="Np. art. 21 ust. 1 pkt 148 ma inne brzmienie niż w Dzienniku Ustaw; brakuje ustawy o …"></textarea></label>' +
      '<input type="text" name="www" tabindex="-1" autocomplete="off" class="fb-hp" aria-hidden="true">' +
      '<div class="fb-act"><button type="submit" class="btn" value="send">Wyślij</button>' +
      '<button type="button" class="btn ghost" data-close>Anuluj</button></div>' +
      '<div class="fb-out" role="status" aria-live="polite"></div></form>';
    document.body.appendChild(dlg);
    dlg.querySelector("[data-close]").addEventListener("click", function () { dlg.close(); });
    dlg.addEventListener("click", function (e) { if (e.target === dlg) dlg.close(); });
    dlg.querySelector("form").addEventListener("submit", send);
  }

  function open() {
    var sel = String(window.getSelection ? window.getSelection() : "").trim();
    quote = sel.slice(0, 1000);
    if (!dlg) build();
    var q = dlg.querySelector(".fb-q");
    q.hidden = !quote;
    q.textContent = quote ? "Zaznaczony fragment: „" + quote + "”" : "";
    if (quote) dlg.querySelector("select").value = "blad-tekstu";
    dlg.querySelector(".fb-out").innerHTML = "";
    opened = Date.now();
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
    dlg.querySelector("textarea").focus();
    track("Uwagi: otwarcie");
  }

  function send(e) {
    e.preventDefault();
    var f = e.target, out = f.querySelector(".fb-out"), btn = f.querySelector("[type=submit]");
    var kind = f.kind.value, msg = f.msg.value.trim();
    if (msg.length < 10) { out.textContent = "Napisz co najmniej kilka słów."; return; }
    btn.disabled = true;
    out.textContent = "Wysyłam…";
    fetch("/api/feedback", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind: kind, message: msg, quote: quote, page: location.pathname + location.search + location.hash,
                             www: f.www.value, ms: Date.now() - opened })
    }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (x) {
        if (!x.ok) throw new Error(x.j && x.j.error || "błąd");
        out.innerHTML = 'Dziękujemy! Zgłoszenie <a href="' + esc(x.j.url) + '" target="_blank" rel="noopener">#' + x.j.number +
          "</a> jest na GitHubie – możesz je obserwować.";
        f.msg.value = "";
        track("Uwagi: wysłane", { rodzaj: kind });
      })
      .catch(function () {
        out.innerHTML = 'Nie udało się wysłać automatycznie. <a href="' + esc(issueUrl(kind, msg)) +
          '" target="_blank" rel="noopener">Otwórz gotowe zgłoszenie na GitHubie</a>' +
          (MAIL ? ' albo <a href="mailto:' + esc(MAIL) + "?subject=" + encodeURIComponent("Lewo: uwaga") + "&body=" +
            encodeURIComponent(msg + "\n\nStrona: " + location.href) + '">wyślij e-mail</a>' : "") + ".";
        track("Uwagi: zapasowe");
      })
      .then(function () { btn.disabled = false; });
  }

  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-feedback]");
    if (b) { e.preventDefault(); open(); }
    var a = e.target.closest && e.target.closest(".kontakt a, a.gh");
    if (a) track("Kontakt: link", { cel: a.textContent.trim().slice(0, 40) });
  });
  // zaznaczenie tekstu ustawy podpowiada zgłoszenie błędu w tym fragmencie
  document.addEventListener("mousedown", function (e) {
    if (e.target.closest && e.target.closest("[data-feedback]")) e.preventDefault();  // nie gub zaznaczenia przy kliknięciu
  });
})();
