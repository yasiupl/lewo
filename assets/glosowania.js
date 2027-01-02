// Przeglądarka głosowań Sejmu: dane pobierane na żywo z API Sejmu (api.sejm.gov.pl).
// Adres strony: /glosowania#<kadencja>/<posiedzenie>/<numer głosowania>.
(function () {
  var root = document.getElementById("gl");
  if (!root) return;
  var API = "https://api.sejm.gov.pl/sejm";
  var V = { YES: "za", NO: "przeciw", ABSTAIN: "wstrzymał się", ABSENT: "nie głosował", PRESENT: "obecny",
            VOTE_VALID: "głos na liście", VOTE_INVALID: "głos nieważny" };
  var CLS = { YES: "vy", NO: "vn", ABSTAIN: "va" };
  var MAJ = { SIMPLE_MAJORITY: "zwykła większość", ABSOLUTE_MAJORITY: "bezwzględna większość",
              STATUTORY_MAJORITY: "większość ustawowa", MAJORITY_THREE_FIFTHS: "3/5 głosów", MAJORITY_TWO_THIRDS: "2/3 głosów" };
  var sel = document.getElementById("gl-t"), out = document.getElementById("gl-out");

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; });
  }
  function get(p) {
    return fetch(API + p, { headers: { Accept: "application/json" } }).then(function (r) {
      if (!r.ok) throw new Error("API Sejmu: " + r.status);
      return r.json();
    });
  }
  function fail(e) { out.innerHTML = '<p class="banner">Nie udało się pobrać danych: ' + esc(e.message) + "</p>"; }
  function wait() { out.innerHTML = '<p class="note">Wczytuję dane z API Sejmu…</p>'; }
  function day(d) { d = String(d || "").slice(0, 10).split("-"); return d.length === 3 ? d[2] + "." + d[1] + "." + d[0] : ""; }
  function bar(v) {
    var T = (v.yes || 0) + (v.no || 0) + (v.abstain || 0) + (v.notParticipating || 0) || 1;
    var p = function (x) { return (100 * (x || 0) / T).toFixed(2) + "%"; };
    return '<div class="vote"><i class="vy" style="width:' + p(v.yes) + '"></i><i class="vn" style="width:' + p(v.no) +
      '"></i><i class="va" style="width:' + p(v.abstain) + '"></i></div><div class="vl"><span>za <b>' + v.yes +
      "</b></span><span>przeciw <b>" + v.no + "</b></span><span>wstrz. <b>" + v.abstain + "</b></span><span>nie głos. <b>" +
      v.notParticipating + "</b></span></div>";
  }

  function sittings(t) {
    wait();
    get("/term" + t + "/votings").then(function (d) {
      var by = {};
      d.forEach(function (x) { (by[x.proceeding] = by[x.proceeding] || []).push(x); });
      var keys = Object.keys(by).map(Number).sort(function (a, b) { return b - a; });
      out.innerHTML = "<h2>Posiedzenia z głosowaniami (" + keys.length + ")</h2>" +
        '<div class="scroll"><table class="ops"><thead><tr><th>Posiedzenie</th><th>Dni</th><th class="num">Głosowań</th></tr></thead><tbody>' +
        keys.map(function (k) {
          var n = by[k].reduce(function (a, x) { return a + x.votingsNum; }, 0);
          return '<tr><td><a href="#' + t + "/" + k + '">posiedzenie ' + k + "</a></td><td>" +
            by[k].map(function (x) { return day(x.date); }).join(", ") + '</td><td class="num">' + n + "</td></tr>";
        }).join("") + "</tbody></table></div>";
    }).catch(fail);
  }

  function sitting(t, s) {
    wait();
    get("/term" + t + "/votings/" + s).then(function (d) {
      d.sort(function (a, b) { return a.votingNumber - b.votingNumber; });
      out.innerHTML = '<p class="crumbs"><a href="#' + t + '">' + t + ". kadencja</a> › posiedzenie " + s + "</p>" +
        "<h2>Głosowania na posiedzeniu " + s + " (" + d.length + ")</h2>" +
        '<div class="filt"><input type="search" placeholder="temat, druk, poprawka" data-filter="#gl-list" aria-label="Szukaj głosowania"></div>' +
        '<div class="scroll"><table class="ops" id="gl-list"><thead><tr><th class="num">Nr</th><th>Data</th><th>Przedmiot</th>' +
        '<th class="num">za / przeciw / wstrz.</th></tr></thead><tbody>' +
        d.map(function (v) {
          return '<tr><td class="num"><a href="#' + t + "/" + s + "/" + v.votingNumber + '">' + v.votingNumber + "</a></td><td class=\"d\">" +
            day(v.date) + " " + String(v.date || "").slice(11, 16) + '</td><td><a href="#' + t + "/" + s + "/" + v.votingNumber + '">' +
            esc(v.topic || v.description || "") + '</a><div class="note">' + esc(v.title || "") + '</div></td><td class="num">' +
            (v.kind === "ON_LIST" ? "na liście" : v.yes + " / " + v.no + " / " + v.abstain) + "</td></tr>";
        }).join("") + "</tbody></table></div>";
      window.lewoFilters && window.lewoFilters(out);
    }).catch(fail);
  }

  function voting(t, s, n) {
    wait();
    get("/term" + t + "/votings/" + s + "/" + n).then(function (v) {
      var clubs = {}, keys = ["YES", "NO", "ABSTAIN", "ABSENT"];
      (v.votes || []).forEach(function (x) {
        var c = clubs[x.club || "–"] = clubs[x.club || "–"] || {};
        c[x.vote] = (c[x.vote] || 0) + 1;
        if (keys.indexOf(x.vote) < 0) keys.push(x.vote);
      });
      var cl = Object.keys(clubs).sort(function (a, b) {
        var s1 = 0, s2 = 0, k; for (k in clubs[a]) s1 += clubs[a][k]; for (k in clubs[b]) s2 += clubs[b][k]; return s2 - s1;
      });
      var votes = (v.votes || []).slice().sort(function (a, b) {
        return (a.lastName + " " + a.firstName).localeCompare(b.lastName + " " + b.firstName, "pl");
      });
      var static_ = "https://www.sejm.gov.pl/Sejm" + t + ".nsf/agent.xsp?symbol=glosowania&NrKadencji=" + t + "&NrPosiedzenia=" + s + "&NrGlosowania=" + n;
      out.innerHTML = '<p class="crumbs"><a href="#' + t + '">' + t + '. kadencja</a> › <a href="#' + t + "/" + s + '">posiedzenie ' + s +
        "</a> › głosowanie " + n + "</p><h2>" + esc(v.topic || v.description || "Głosowanie") + "</h2>" +
        '<p class="lead">' + esc(v.title || "") + "</p><p class=\"note\">" + day(v.date) + ", " + String(v.date || "").slice(11, 16) +
        " · " + esc(MAJ[v.majorityType] || v.majorityType || "") + ' · <a href="' + static_ + '">wynik na sejm.gov.pl</a></p>' +
        (v.kind === "ON_LIST" ? "" : bar(v)) +
        '<h3>Kluby i koła</h3><div class="scroll"><table class="ops"><thead><tr><th>Klub</th>' +
        keys.map(function (k) { return '<th class="num">' + esc(V[k] || k) + "</th>"; }).join("") + "</tr></thead><tbody>" +
        cl.map(function (c) {
          return "<tr><td>" + esc(c) + "</td>" + keys.map(function (k) { return '<td class="num">' + (clubs[c][k] || "") + "</td>"; }).join("") + "</tr>";
        }).join("") + "</tbody></table></div>" +
        '<h3>Posłowie (<span data-count-for="#gl-mp">' + votes.length + "</span>)</h3>" +
        '<div class="filt"><input type="search" placeholder="nazwisko albo klub" data-filter="#gl-mp" aria-label="Szukaj posła">' +
        '<span class="vf" data-for="#gl-mp"><button type="button" data-f="" aria-pressed="true">wszyscy</button>' +
        ["YES", "NO", "ABSTAIN", "ABSENT"].map(function (k) { return '<button type="button" data-f="' + k + '">' + V[k] + "</button>"; }).join("") +
        '</span></div><div class="scroll"><table class="ops" id="gl-mp"><thead><tr><th>Poseł</th><th>Klub</th><th>Głos</th></tr></thead><tbody>' +
        votes.map(function (x) {
          var lv = x.listVotes ? " " + esc(Object.keys(x.listVotes).map(function (k) { return k + ": " + (V[x.listVotes[k]] || x.listVotes[k]); }).join(", ")) : "";
          return '<tr data-v="' + esc(x.vote) + '"><td>' + esc(x.lastName + " " + x.firstName) + "</td><td>" + esc(x.club || "") +
            '</td><td><span class="vt ' + (CLS[x.vote] || "") + '">' + esc(V[x.vote] || x.vote) + "</span>" + lv + "</td></tr>";
        }).join("") + "</tbody></table></div>";
      window.lewoFilters && window.lewoFilters(out);
    }).catch(fail);
  }

  function route(first) {
    var h = location.hash.replace(/^#/, "").split("/").filter(Boolean).map(Number);
    if (!h.length || !h[0]) { sittings(sel.value); return; }
    sel.value = String(h[0]);
    if (h.length === 1) sittings(h[0]);
    else if (h.length === 2) sitting(h[0], h[1]);
    else voting(h[0], h[1], h[2]);
    if (first !== true) root.scrollIntoView({ block: "start" });
  }
  sel.addEventListener("change", function () { location.hash = sel.value; });
  window.addEventListener("hashchange", route);
  route(true);
})();
