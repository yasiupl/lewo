// Prawo: drzewo i spis (/prawo) oraz tekst aktu (/prawo/DU/2024/1) z gałęzi danych `obecne`.
// Gałąź odświeża się codziennie bez przebudowy strony, więc indeks, powiązania i pliki .tex czytamy w przeglądarce.
// Drzewo: Konstytucja → ustawy → akty wydane na ich podstawie (po artykułach), wyroki TK i nowelizacje (powiazania.json).
// Akty uchylone i wygasłe (uchylone.json, same metryczki z ELI) wczytujemy dopiero na żądanie: filtr „Uchylone” albo sekcja drzewa.
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const sup = s => esc(s).replace(/\[([0-9a-z]+)\]/g, '<sup>$1</sup>');
  const hist = (() => { try { return JSON.parse($('obhist').textContent); } catch (e) { return {}; } })();
  // ustawy z pełną historią zmian w Lewie (gałąź prawo, strona /akt/…)
  const histOpis = h => num(h.v) + ' ' + plural(h.v, 'wersja', 'wersje', 'wersji') + (h.od ? ' od ' + h.od.slice(0, 4) : '');
  const histBadge = h => h ? ' <a class="obhb" href="/akt/' + h.s + '" title="Pełna historia zmian w Lewie: każda nowelizacja jako commit">historia zmian · ' + histOpis(h) + ' →</a>' : '';
  const dzu = eli => { const [p, y, n] = eli.split('/'); return (p === 'DU' ? 'Dz.U.' : 'M.P.') + ' ' + y + ' poz. ' + n; };
  const isap = eli => { const [p, y, n] = eli.split('/'); return 'https://isap.sejm.gov.pl/isap.nsf/DocDetails.xsp?id=W' + p + y + String(n).padStart(7, '0'); };
  const fmt = d => d ? d.slice(8, 10) + '.' + d.slice(5, 7) + '.' + d.slice(0, 4) : '';
  const WARIANT = {U: 'tekst ujednolicony ISAP', T: 'tekst aktu z ELI', O: 'tekst ogłoszony'};
  const plural = (n, a, b, c) => n === 1 ? a : (n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 10 || n % 100 >= 20)) ? b : c;
  const num = n => n.toLocaleString('pl-PL');
  const BASE = '/prawo';
  const KONST = 'DU/1997/483';
  const UMOWY = new Set(['Umowa międzynarodowa', 'Konwencja', 'Protokół', 'Porozumienie', 'Traktat', 'Umowa', 'Układ', 'Karta', 'Pakt', 'Statut']);
  const RX_ZM = /\bo zmianie\b|\bzmieniając[aey]\b/i;

  // „art. 237(15) par. 1”, „art. 237[15] ust. 2”, „§ 2 pkt 1” -> id jednostki najwyższego rzędu: art-237_15, par-2
  const unitKey = s => {
    const m = String(s || '').match(/^\s*(art\.|§|par\.)\s*(\d+[a-z]*)(?:\s*[\[(](\d+[a-z]*)[\])])?/i);
    return m ? (/^art/i.test(m[1]) ? 'art-' : 'par-') + m[2].toLowerCase() + (m[3] ? '_' + m[3] : '') : '';
  };
  const unitLabel = s => sup(String(s || '').replace(/\((\d+[a-z]*)\)/g, '[$1]').replace(/\bpar\./g, '§'));
  const keyOrder = k => { const m = k.match(/^(art|par)-(\d+)([a-z]*)(?:_(\d+))?/); return m ? [m[1] === 'art' ? 0 : 1, +m[2], m[3], +(m[4] || 0)] : [9, 0, '', 0]; };
  const cmpKey = (a, b) => { const x = keyOrder(a), y = keyOrder(b); for (let i = 0; i < 4; i++) { if (x[i] < y[i]) return -1; if (x[i] > y[i]) return 1; } return 0; };

  // krótka nazwa do drzewa: bez „Ustawa z dnia … r.”, „Rozporządzenie Ministra … z dnia … r.”
  const short = (t, typ) => {
    if (typ === 'Orzeczenie') {
      const s = t.match(/sygn\.?\s*akt\s*([A-Z]+\s*\d+\/\d+)/i), d = t.match(/z dnia (\d+ \S+ \d{4})/);
      return 'Wyrok TK' + (s ? ' ' + s[1] : '') + (d ? ' z ' + d[1] + ' r.' : '');
    }
    const u = t.replace(/^(Ustawa|Ustawa Konstytucyjna|Dekret|Kodeks)\s+z dnia \d+ \S+ \d{4} r\.\s*(?:[-–—]\s*)?/i, '');
    if (u !== t) return u.charAt(0).toUpperCase() + u.slice(1);
    const w = t.match(/\b(w sprawie|zmieniające|o zmianie|dotyczące)\b.*$/i);
    return w ? t.replace(/\s+z dnia \d+ \S+ \d{4} r\..*$/i, '').replace(/^Rozporządzenie\s+/i, 'Rozp. ') + ' ' + w[0] : t;
  };

  // ------------------------------------------------------------- dane: indeks + powiązania
  const loadIndex = src => fetch(src + '/indeks.json').then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); }).then(d => {
    const i = Object.fromEntries(d.pola.map((p, j) => [p, j]));
    const all = d.akty.map(r => {
      const eli = r[i.eli], [, y, n] = eli.split('/');
      return {eli, t: r[i.tytul], typ: r[i.typ], st: r[i.status], w: r[i.wariant], z: r[i.zmiana], d: r[i.dodano], y: +y, n: +n,
        k: (r[i.tytul] + ' ' + eli + ' ' + dzu(eli) + ' ' + y + '/' + n + ' ' + r[i.typ]).toLowerCase()};
    });
    return {meta: d, all, by: Object.fromEntries(all.map(a => [a.eli, a]))};
  });
  const loadRel = src => fetch(src + '/powiazania.json').then(r => r.ok ? r.json() : {}).catch(() => ({}));
  let uchP = null;
  const loadUch = src => uchP || (uchP = fetch(src + '/uchylone.json').then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); }).then(d => {
    const i = Object.fromEntries(d.pola.map((p, j) => [p, j]));
    const all = d.akty.map(r => {
      const eli = r[i.eli], [, y, n] = eli.split('/');
      return {eli, t: r[i.tytul], typ: r[i.typ], st: r[i.status], o: r[i.ogloszono], y: +y, n: +n, u: 1,
        k: (r[i.tytul] + ' ' + eli + ' ' + dzu(eli) + ' ' + y + '/' + n + ' ' + r[i.typ] + ' ' + r[i.status]).toLowerCase()};
    });
    return {meta: d, all, by: Object.fromEntries(all.map(a => [a.eli, a]))};
  }).catch(e => { uchP = null; throw e; }));
  const rowU = a => '<li class="obrow obu"><a class="at" href="' + BASE + '/' + a.eli + '">' + esc(a.t) + '</a><div class="note">' +
    esc(dzu(a.eli)) + ' · ' + esc(a.typ) + ' · <b class="obst">' + esc(a.st) + '</b>' + (a.o ? ' · ogłoszony ' + esc(fmt(a.o)) : '') +
    ' · bez tekstu w Lewie</div></li>';

  // odwrócone powiązania: akt -> wykonawcze (z artykułem), wyroki (z przepisami), nowelizacje; akt -> rodzice
  const buildRel = (p, by) => {
    const kids = {}, up = {};
    const K = e => kids[e] || (kids[e] = {wyk: [], wyr: [], now: [], wz: []});
    const U = e => up[e] || (up[e] = []);
    for (const [c, xs] of Object.entries(p.zmienia || {})) {
      const a = by[c];
      if (!a || !RX_ZM.test(a.t)) continue;
      const cele = xs.filter(x => by[x] && x !== c);
      cele.forEach(x => { K(x).now.push(c); U(c).push({eli: x, rel: 'now'}); });
    }
    for (const [c, xs] of Object.entries(p.podstawa || {})) {
      if (!by[c] || (up[c] || []).some(u => u.rel === 'now')) continue;      // nowelizację pokazujemy przy akcie zmienianym
      for (const [x, art] of xs) if (by[x] && x !== c) { K(x).wyk.push({eli: c, art, key: unitKey(art)}); U(c).push({eli: x, rel: 'wyk', art}); }
    }
    for (const [c, xs] of Object.entries(p.dotyczy || {})) {
      if (!by[c]) continue;
      for (const [x, przepisy] of xs) if (by[x]) { K(x).wyr.push({eli: c, przepisy}); U(c).push({eli: x, rel: 'wyr', przepisy}); }
    }
    for (const [c, ws] of Object.entries(p.wzorce || {})) if (by[c]) for (const w of ws) K(KONST).wz.push({eli: c, art: w, key: unitKey(w)});
    return {kids, up};
  };

  const relNote = (k, sep) => {
    if (!k) return '';
    const out = [];
    if (k.wyk.length) out.push(k.wyk.length + ' ' + plural(k.wyk.length, 'akt wykonawczy', 'akty wykonawcze', 'aktów wykonawczych'));
    if (k.wyr.length) out.push(k.wyr.length + ' ' + plural(k.wyr.length, 'wyrok TK', 'wyroki TK', 'wyroków TK'));
    if (k.now.length) out.push(k.now.length + ' ' + plural(k.now.length, 'nowelizacja', 'nowelizacje', 'nowelizacji'));
    return out.join(sep || ' · ');
  };
  const link = (a, label) => '<a href="' + BASE + '/' + a.eli + '" title="' + esc(a.t) + '">' + esc(label || short(a.t, a.typ)) + '</a>';

  // ---------------------------------------------------------------- spis i drzewo
  const ob = $('ob');
  if (ob) {
    const src = ob.dataset.src, list = $('oblist'), more = $('obmore'), q = $('obq'), typ = $('obtyp'), wyd = $('obwyd'), stan = $('obstan');
    const count = ob.querySelector('[data-ob-count]'), nowe = $('obnowe'), tree = $('obtree'), histSec = $('ob-hist');
    let all = [], by = {}, rel = {kids: {}, up: {}}, hits = [], shown = 0, uch = null;
    const PAGE = 100;

    const parentNote = a => {
      const u = (rel.up[a.eli] || [])[0];
      if (!u || !by[u.eli]) return '';
      const p = by[u.eli];
      const co = u.rel === 'wyk' ? 'na podstawie ' + (u.art ? unitLabel(u.art) + ' ' : '') : u.rel === 'wyr' ? 'dotyczy ' : 'zmienia ';
      return '<div class="note obup">↳ ' + co + link(p) + '</div>';
    };
    const row = a => {
      if (a.u) return rowU(a);
      const h = hist[a.eli], r = relNote(rel.kids[a.eli]);
      return '<li class="obrow"><a class="at" href="' + BASE + '/' + a.eli + '">' + esc(a.t) + '</a>' + parentNote(a) + '<div class="note">' +
        esc(dzu(a.eli)) + ' · ' + esc(a.typ) + ' · ' + esc(WARIANT[a.w] || a.w) +
        (a.st && a.st !== 'obowiązujący' ? ' · ' + esc(a.st) : '') + (r ? ' · ' + esc(r) : '') +
        '</div>' + histBadge(h) + '</li>';
    };

    // gałąź drzewa: akty podległe danemu aktowi, ładowane dopiero po rozwinięciu
    const kidsHtml = eli => {
      const k = rel.kids[eli];
      if (!k) return '<p class="note">Brak aktów podległych w zbiorze.</p>';
      let h = '';
      if (k.wyk.length) {
        const grupy = {};
        k.wyk.forEach(x => { (grupy[x.key] || (grupy[x.key] = [])).push(x); });
        h += '<h4>Wydane na podstawie tego aktu <span class="note">' + k.wyk.length + '</span></h4><ul class="obkids">' +
          Object.keys(grupy).sort(cmpKey).map(g => '<li><b>' + (g ? '<a href="' + BASE + '/' + eli + '#' + g + '">' + unitLabel(grupy[g][0].art.replace(/\s+(ust\.|par\.|pkt|lit\.|§).*$/, '')) + '</a>' : 'bez wskazanego artykułu') + '</b><ul>' +
            grupy[g].map(x => '<li>' + link(by[x.eli]) + (x.art && /\s(ust\.|par\.|pkt|lit\.|§)/.test(x.art) ? ' <span class="note">(' + unitLabel(x.art) + ')</span>' : '') +
              (rel.kids[x.eli] ? ' <span class="note">· ' + esc(relNote(rel.kids[x.eli])) + '</span>' : '') + '</li>').join('') + '</ul></li>').join('') + '</ul>';
      }
      if (k.wyr.length) h += '<h4>Wyroki Trybunału Konstytucyjnego <span class="note">' + k.wyr.length + '</span></h4><ul class="obkids">' +
        k.wyr.map(x => '<li>' + link(by[x.eli]) + (x.przepisy.length ? ' <span class="note">– ' + x.przepisy.map(unitLabel).join(', ') + '</span>' : '') + '</li>').join('') + '</ul>';
      if (k.now.length) h += '<h4>Nowelizacje w zbiorze <span class="note">' + k.now.length + '</span></h4><ul class="obkids">' +
        k.now.map(e => '<li>' + link(by[e], by[e].t) + '</li>').join('') + '</ul>';
      return h;
    };
    const node = a => {
      const r = relNote(rel.kids[a.eli]);
      const lab = '<a class="at" href="' + BASE + '/' + a.eli + '">' + esc(short(a.t, a.typ)) + '</a><span class="note"> ' + esc(dzu(a.eli)) + (r ? ' · ' + esc(r) : '') + '</span>' + histBadge(hist[a.eli]);
      return r ? '<li class="obnode"><details data-eli="' + esc(a.eli) + '"><summary>' + lab + '</summary><div class="obsub"></div></details></li>'
        : '<li class="obnode leaf">' + lab + '</li>';
    };
    const section = (id, tytul, opis, xs, open) => '<details class="obsec" id="' + id + '"' + (open ? ' open' : '') + '><summary><h2 class="sec">' + esc(tytul) +
      ' <span class="note">' + num(xs.length) + '</span></h2></summary>' + (opis ? '<p class="note">' + opis + '</p>' : '') +
      '<ul class="obtree" data-sec="' + id + '"></ul><p><button type="button" class="obsecmore" hidden>Pokaż więcej</button></p></details>';

    const renderTree = () => {
      const k = rel.kids[KONST];
      const top = all.filter(a => a.eli !== KONST && !(rel.up[a.eli] || []).length);
      const waga = a => { const x = rel.kids[a.eli]; return x ? x.wyk.length + x.wyr.length + x.now.length : 0; };
      const ustawy = top.filter(a => a.typ === 'Ustawa' || a.typ === 'Ustawa Konstytucyjna' || a.typ === 'Kodeks').sort((a, b) => waga(b) - waga(a) || short(a.t).localeCompare(short(b.t), 'pl'));
      const umowy = top.filter(a => UMOWY.has(a.typ)).sort((a, b) => b.y - a.y || b.n - a.n);
      const reszta = top.filter(a => a.eli.startsWith('DU/') && !ustawy.includes(a) && !UMOWY.has(a.typ)).sort((a, b) => b.y - a.y || b.n - a.n);
      const mp = top.filter(a => a.eli.startsWith('MP/') && !ustawy.includes(a) && !UMOWY.has(a.typ)).sort((a, b) => b.y - a.y || b.n - a.n);
      const kon = by[KONST];
      const pod = all.length - top.length - 1;
      tree.innerHTML = (kon ? '<div class="obkonst"><a class="at" href="' + BASE + '/' + KONST + '">' + esc(kon.t) + '</a><p class="note">' +
        'Na szczycie hierarchii (art. 87 i 8 Konstytucji). Pod nią ustawy, a pod ustawami akty wydane na ich podstawie, wyroki TK i nowelizacje. ' +
        (k && k.wz.length ? 'W tekście Konstytucji przy każdym artykule widać wyroki TK, w których był wzorcem kontroli (' + num(new Set(k.wz.map(x => x.eli)).size) + ' wyroków). ' : '') +
        'ELI nie wskazuje, który artykuł Konstytucji wykonuje dana ustawa, więc ustawy wiszą pod Konstytucją jako całością.</p></div>' : '') +
        '<div class="obunder">' +
        section('ob-ustawy', 'Ustawy', 'Kolejność: najpierw ustawy z największą liczbą aktów podległych. ' + num(pod) + ' ' + plural(pod, 'akt wisi', 'akty wiszą', 'aktów wisi') +
          ' pod innym aktem (podstawa prawna albo akt zmieniany według ELI, wyrok TK według sentencji).', ustawy, true) +
        section('ob-umowy', 'Umowy międzynarodowe', 'Ratyfikowane umowy, konwencje i protokoły (art. 87 i 91 Konstytucji).', umowy) +
        section('ob-du', 'Pozostałe akty Dziennika Ustaw', 'Akty, dla których ELI nie podaje podstawy prawnej w zbiorze obowiązującym: m.in. rozporządzenia wydane na podstawie uchylonych ustaw, dekrety, wyroki TK bez wskazanego aktu.', reszta) +
        section('ob-mp', 'Monitor Polski', 'Uchwały, zarządzenia i postanowienia bez podstawy prawnej w zbiorze.', mp) +
        '<details class="obsec" id="ob-uch"><summary><h2 class="sec">Uchylone i wygasłe <span class="note" data-uch-count></span></h2></summary>' +
        '<p class="note">Akty, które według ELI przestały obowiązywać: uchylone, uznane za uchylone, wygasłe albo bez podstawy prawnej. ' +
        'Na razie sama metryczka (tytuł, status, data ogłoszenia) i odsyłacz do ISAP; teksty i historię dokładamy w kolejnym etapie. ' +
        'Od najnowszych; szukasz konkretnego, wybierz w filtrze „Uchylone i wygasłe”.</p>' +
        '<ul class="oblist" data-sec="ob-uch"></ul><p><button type="button" class="obsecmore" hidden>Pokaż więcej</button></p></details></div>';
      const listy = {'ob-ustawy': ustawy, 'ob-umowy': umowy, 'ob-du': reszta, 'ob-mp': mp};
      tree.querySelectorAll('.obsec').forEach(sec => {
        const ul = sec.querySelector('ul'), btn = sec.querySelector('.obsecmore');
        let n = 0, xs = listy[sec.id];
        if (sec.id === 'ob-uch') {
          const dalejU = () => { ul.insertAdjacentHTML('beforeend', xs.slice(n, n + PAGE).map(rowU).join('')); n += PAGE; btn.hidden = n >= xs.length; };
          btn.addEventListener('click', dalejU);
          sec.addEventListener('toggle', () => {
            if (!sec.open || xs) return;
            ul.innerHTML = '<li class="empty">Wczytuję listę uchylonych…</li>';
            loadUch(src).then(u => { xs = u.all; ul.innerHTML = ''; sec.querySelector('[data-uch-count]').textContent = num(xs.length); dalejU(); })
              .catch(e => { ul.innerHTML = '<li class="empty">Nie udało się wczytać listy (' + esc(e.message) + ').</li>'; });
          });
          return;
        }
        const dalej = () => { ul.insertAdjacentHTML('beforeend', xs.slice(n, n + PAGE).map(node).join('')); n += PAGE; btn.hidden = n >= xs.length; };
        btn.addEventListener('click', dalej);
        if (sec.open) dalej(); else sec.addEventListener('toggle', () => { if (!n) dalej(); }, {once: true});
      });
      tree.addEventListener('toggle', e => {
        const d = e.target;
        if (d.tagName !== 'DETAILS' || !d.dataset.eli || !d.open) return;
        const sub = d.querySelector('.obsub');
        if (!sub.dataset.done) { sub.innerHTML = kidsHtml(d.dataset.eli); sub.dataset.done = 1; }
      }, true);
    };

    const render = reset => {
      if (reset) { list.innerHTML = ''; shown = 0; }
      const part = hits.slice(shown, shown + PAGE);
      if (!hits.length) list.innerHTML = '<li class="empty">Żaden akt nie pasuje. Spróbuj krótszego fragmentu tytułu albo samego numeru pozycji.</li>';
      else list.insertAdjacentHTML('beforeend', part.map(row).join(''));
      shown += part.length;
      more.hidden = shown >= hits.length;
    };
    // „Dz.U. 2024 poz. 1”, „M.P. z 2025 r. poz. 3”, „DU/2024/1” – adres publikacji wskazuje dokładnie jeden akt
    const CYT = /\b(dz\.?\s*u|m\.?\s*p)\.?\s*(?:z\s*)?(\d{4})\s*(?:r\.?)?\s*poz\.?\s*(\d+)\b|\b(du|mp)\/(\d{4})\/(\d+)\b/i;
    const filter = () => {
      let s = q.value.toLowerCase(), eliQ = '';
      const c = s.match(CYT);
      if (c) {
        eliQ = (c[1] ? (/^d/.test(c[1]) ? 'DU' : 'MP') + '/' + c[2] + '/' + (+c[3]) : c[4].toUpperCase() + '/' + c[5] + '/' + (+c[6]));
        s = s.replace(CYT, ' ');
      }
      const terms = s.split(/\s+/).filter(Boolean), t = typ.value, w = wyd.value, st = stan.value;
      // uchylone wczytujemy dopiero, gdy filtr ich potrzebuje; do tego czasu pokazujemy, że trwa wczytywanie
      if (st && !uch) {
        count.textContent = 'wczytuję uchylone…';
        loadUch(src).then(u => { uch = u.all; fillTypes(); filter(); })
          .catch(e => { count.textContent = 'brak listy uchylonych (' + e.message + ')'; });
        return;
      }
      const pool = st === 'uchylone' ? uch : st === 'wszystkie' ? all.concat(uch).sort((a, b) => b.y - a.y || b.n - a.n) : all;
      const szukam = !!(terms.length || eliQ || t || w || st);
      // bez zapytania: drzewo; z zapytaniem albo filtrem stanu: płaska lista trafień
      tree.hidden = szukam; nowe.hidden = szukam; list.hidden = !szukam;
      if (histSec) histSec.hidden = szukam;
      // polska odmiana: „podatek dochodowy” ma znaleźć „o podatku dochodowym”, więc długie słowa skracamy do rdzenia
      const stems = terms.map(x => x.length > 5 ? x.slice(0, Math.max(5, x.length - 3)) : x);
      hits = pool.filter(a => (!eliQ || a.eli === eliQ) && (!t || a.typ === t) && (!w || a.eli.startsWith(w + '/')) && stems.every(x => a.k.includes(x)));
      if (terms.length) {
        // najpierw akt, którego tytuł zawiera całe zapytanie i który niczego nie zmienia (np. sam Kodeks pracy, nie nowelizacje)
        const rx = stems.map(x => x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('\\S*\\s+');
        const inT = new RegExp(rx, 'i'), atEnd = new RegExp(rx + '\\S*\\.?$', 'i');
        const score = a => (inT.test(a.t) ? 4 : 0) + (atEnd.test(a.t) ? 3 : 0) + (RX_ZM.test(a.t) ? 0 : 2) + (a.typ === 'Ustawa' ? 1 : 0);
        // przy równej punktacji krótszy tytuł: „Kodeks pracy” przed „Przepisy wprowadzające Kodeks pracy”
        hits = hits.map((a, i) => [score(a), a.t.length, i, a]).sort((x, y) => y[0] - x[0] || x[1] - y[1] || x[2] - y[2]).map(x => x[3]);
      }
      count.textContent = num(szukam ? hits.length : all.length) + ' ' + plural(szukam ? hits.length : all.length, 'akt', 'akty', 'aktów') +
        (szukam ? '' : ' obowiązujących');
      if (szukam) render(true); else { list.innerHTML = ''; more.hidden = true; }
      const u = new URL(location.href);
      for (const [k, v] of [['q', q.value.trim()], ['stan', st], ['typ', t], ['wyd', w]]) v ? u.searchParams.set(k, v) : u.searchParams.delete(k);
      history.replaceState(null, '', u);
    };
    let tm = 0;
    q.addEventListener('input', () => { clearTimeout(tm); tm = setTimeout(filter, 150); });
    typ.addEventListener('change', filter);
    stan.addEventListener('change', filter);
    wyd.addEventListener('change', filter);
    more.addEventListener('click', () => render(false));
    // rodzaje aktów z liczbami dla bieżącego filtra stanu (wybrany rodzaj zostaje, nawet z zerem)
    const fillTypes = () => {
      const st = stan.value, pool = st === 'uchylone' ? (uch || []) : st === 'wszystkie' ? all.concat(uch || []) : all;
      const typy = {}, cur = typ.value;
      pool.forEach(a => { typy[a.typ] = (typy[a.typ] || 0) + 1; });
      if (cur && !typy[cur]) typy[cur] = 0;
      typ.innerHTML = '<option value="">Wszystkie rodzaje</option>' + Object.entries(typy).sort((a, b) => b[1] - a[1]).map(([k, v]) =>
        '<option value="' + esc(k) + '">' + esc(k) + ' (' + num(v) + ')</option>').join('');
      typ.value = cur;
    };
    stan.addEventListener('change', fillTypes);

    Promise.all([loadIndex(src), loadRel(src)]).then(([ix, p]) => {
      all = ix.all; by = ix.by; rel = buildRel(p, by);
      const d = ix.meta;
      all.sort((a, b) => b.y - a.y || b.n - a.n || a.eli.localeCompare(b.eli));
      fillTypes();
      // nowe w zbiorze: akty dodane po pierwszym zrzucie (pierwszy zrzut to cały zbiór naraz)
      const fresh = all.filter(a => a.d > d.pierwszy_zrzut).sort((a, b) => b.d.localeCompare(a.d) || b.y - a.y || b.n - a.n);
      if (fresh.length) {
        const days = [...new Set(fresh.map(a => a.d))].slice(0, 5);
        nowe.innerHTML = '<details class="obsec"><summary><h2 class="sec">Nowe w zbiorze <span class="note">' + num(fresh.length) + '</span></h2></summary>' +
          '<p class="note">Stan na ' + fmt(d.stan) + '. Akty dodane do zbioru w ostatnich dniach: świeżo ogłoszone albo starsze, które ELI dopiero ' +
          'oznaczyło jako obowiązujące.</p>' + days.map(day => {
          const xs = fresh.filter(a => a.d === day);
          return '<h3>' + fmt(day) + ' <span class="note">' + xs.length + ' ' + plural(xs.length, 'akt', 'akty', 'aktów') + '</span></h3>' +
            '<ul class="oblist">' + xs.slice(0, 20).map(row).join('') + '</ul>' +
            (xs.length > 20 ? '<p class="note">…i ' + (xs.length - 20) + ' więcej (wyszukaj po typie albo tytule).</p>' : '');
        }).join('') + '</details>';
      }
      renderTree();
      const u = new URL(location.href);
      q.value = u.searchParams.get('q') || '';
      stan.value = ['uchylone', 'wszystkie'].includes(u.searchParams.get('stan')) ? u.searchParams.get('stan') : '';
      if (u.searchParams.get('typ')) { typ.insertAdjacentHTML('beforeend', '<option>' + esc(u.searchParams.get('typ')) + '</option>'); typ.value = u.searchParams.get('typ'); }
      wyd.value = u.searchParams.get('wyd') || '';
      filter();
    }).catch(e => {
      tree.innerHTML = '<p class="empty">Nie udało się wczytać spisu (' + esc(e.message) + '). Pliki są też w gałęzi <code>obecne</code> na GitHubie.</p>';
      count.textContent = '–';
    });
  }

  // ---------------------------------------------------------------- tekst aktu
  const oba = $('oba');
  if (!oba) return;
  const law = $('law'), side = $('obside'), title = $('obtitle'), metaEl = $('obmeta'), upEl = $('obup');
  const m = location.pathname.match(/\/prawo\/(DU|MP)\/(\d{4})\/(\d+)\/?$/);
  const qe = new URL(location.href).searchParams.get('eli');
  const eli = m ? m[1] + '/' + m[2] + '/' + (+m[3]) : (qe && /^(DU|MP)\/\d{4}\/\d+$/.test(qe) ? qe : '');
  const gitUrl = oba.dataset.git;
  // ustawa z pełną historią: te same zakładki co na /akt/…, ta strona to „Akty wykonawcze i wyroki”
  const tabs = $('obtabs'), hh = eli && hist[eli];
  if (tabs && hh) {
    tabs.innerHTML = [['/akt/' + hh.s, 'Tekst'], ['/akt/' + hh.s + '/historia', 'Historia i projekty'], ['/akt/' + hh.s + '/stan', 'Stan na dzień']]
      .map(([h, t]) => '<a href="' + h + '">' + t + '</a>').join('') + '<a href="' + BASE + '/' + eli + '" aria-current="page">Akty wykonawcze i wyroki</a>';
    tabs.hidden = false;
  }

  // LaTeX formatu Lewo (lewo/latex.py): jedna jednostka na linię, \makro{numer}{treść}
  const HEAD = {dzial: 'DZIAŁ', rozdzial: 'Rozdział', oddzial: 'Oddział', ksiega: 'KSIĘGA', tytul: 'TYTUŁ', czesc: 'CZĘŚĆ'};
  const UNIT = {art: ['art', 0, 'Art. {}.'], paragraf: ['par', 1, '§ {}.'], ust: ['ust', 2, '{}.'], pkt: ['pkt', 3, '{})'],
    lit: ['lit', 4, '{})'], tir: ['tir', 5, '–'], tirr: ['tir2', 6, '– –'], zalacznik: ['zal', 0, 'Załącznik nr {}']};
  const CW = {art: 'art', paragraf: 'par', ust: 'ust', pkt: 'pkt', lit: 'lit', tir: 'tir', tirr: 'tir2', zalacznik: 'zal'};
  const unesc = s => s.replace(/\\textbackslash\{\}/g, '\x00').replace(/\\textasciicircum\{\}/g, '^')
    .replace(/\\textasciitilde\{\}/g, '~').replace(/\\([{}%$&#_])/g, '$1').replace(/\x00/g, '\\');
  const args = (s, i, n) => {
    const out = [];
    for (let k = 0; k < n; k++) {
      while (s[i] === ' ') i++;
      if (s[i] !== '{') throw new Error('oczekiwano {');
      let depth = 0, j = i;
      for (; j < s.length; j++) {
        const c = s[j];
        if (c === '\\') { j++; continue; }
        if (c === '{') depth++;
        else if (c === '}' && --depth === 0) break;
      }
      out.push(s.slice(i + 1, j));
      i = j + 1;
    }
    return out;
  };
  // treść jednostki: akapity \par i tabele \tabela{a & b \\ c & d} -> HTML
  const body = b => {
    const out = [];
    let i = 0, buf = '';
    const flush = () => { if (buf.trim()) out.push(sup(unesc(buf.trim()))); buf = ''; };
    while (i < b.length) {
      if (b.startsWith('\\tabela{', i)) {
        flush();
        const tb = args(b, i + 7, 1)[0];
        let depth = 0, j = i + 7;
        for (; j < b.length; j++) { const c = b[j]; if (c === '\\') { j++; continue; } if (c === '{') depth++; else if (c === '}' && --depth === 0) break; }
        i = j + 1;
        const rows = tb.split(/\s*\\\\\s*/).map(r => '<tr>' + r.split(/(?<!\\)&/).map(c => '<td>' + sup(unesc(c.trim())) + '</td>').join('') + '</tr>');
        out.push('<div class="scroll"><table>' + rows.join('') + '</table></div>');
        continue;
      }
      if (b.startsWith('\\par', i) && !/[a-zA-Z]/.test(b[i + 4] || '')) { flush(); out.push('<br>'); i += 4; continue; }
      buf += b[i++];
    }
    flush();
    return out.join(' ').replace(/^(<br> ?)+|( ?<br>)+$/g, '');
  };

  // relacje przy jednostce najwyższego rzędu (artykuł albo § rozporządzenia)
  const relBox = (key, R, by) => {
    if (!R || !by) return '';
    const wyk = R.wyk.filter(x => x.key === key), wyr = R.wyr.filter(x => x.keys.includes(key)), wz = R.wz.filter(x => x.key === key);
    if (!wyk.length && !wyr.length && !wz.length) return '';
    const sum = [];
    if (wyk.length) sum.push(wyk.length + ' ' + plural(wyk.length, 'akt wykonawczy', 'akty wykonawcze', 'aktów wykonawczych'));
    if (wyr.length) sum.push(wyr.length + ' ' + plural(wyr.length, 'wyrok TK', 'wyroki TK', 'wyroków TK'));
    if (wz.length) { const n = new Set(wz.map(x => x.eli)).size; sum.push(n + ' ' + plural(n, 'wyrok TK', 'wyroki TK', 'wyroków TK') + ' z tym wzorcem'); }
    const li = [];
    wyk.forEach(x => by[x.eli] && li.push('<li><span class="obtag">wykonawczy</span> ' + link(by[x.eli]) + (/\s(ust\.|par\.|pkt|lit\.|§)/.test(x.art) ? ' <span class="note">(' + unitLabel(x.art) + ')</span>' : '') + '</li>'));
    wyr.forEach(x => by[x.eli] && li.push('<li><span class="obtag tk">wyrok TK</span> ' + link(by[x.eli]) + ' <span class="note">– ' + x.przepisy.filter(p => unitKey(p) === key).map(unitLabel).join(', ') + '</span></li>'));
    const wzE = [...new Set(wz.map(x => x.eli))];
    wzE.forEach(e => {
      const w = by[e], cele = (rel0.up[e] || []).filter(u => u.rel === 'wyr').map(u => by[u.eli]).filter(Boolean);
      w && li.push('<li><span class="obtag tk">wyrok TK</span> ' + link(w) + (cele.length ? ' <span class="note">– ' + cele.map(c => link(c)).join(', ') + '</span>' : '') + '</li>');
    });
    return '<details class="obrel"><summary>' + esc(sum.join(' · ')) + '</summary><ul>' + li.join('') + '</ul></details>';
  };
  let rel0 = {kids: {}, up: {}};

  const render = (tex, R, by) => {
    const meta = {}, html = [], stack = [], ids = {}, tirTop = {}, used = new Set();
    let actTitle = '';
    const maJednostki = /\n\\(art|paragraf)\{/.test(tex);
    // łamanie: linia z otwartym nawiasem ciągnie kolejne (\par …, \\ …) – sklejone spacją dają linię logiczną
    const depth = s => { let d = 0; for (let i = 0; i < s.length; i++) { const c = s[i]; if (c === '\\') { i++; continue; } if (c === '{') d++; else if (c === '}') d--; } return d; };
    const logiczne = [];
    { let buf = [], d = 0;
      for (const r of tex.split('\n')) {
        const l = r.trim();
        if (!buf.length && (!l || l[0] === '%')) { logiczne.push(l); continue; }
        buf.push(l); d += depth(l);
        if (d <= 0) { logiczne.push(buf.join(' ')); buf = []; d = 0; }
      }
      if (buf.length) logiczne.push(buf.join(' ')); }
    for (const raw of logiczne) {
      const line = raw;
      if (!line) continue;
      if (line[0] === '%') { const mm = line.match(/^%\s*([^:]+):\s*(.*)$/); if (mm) meta[mm[1].trim()] = mm[2].trim(); continue; }
      const cm = line.match(/^\\([a-z]+)/);
      if (!cm) continue;
      const cmd = cm[1], rest = line.slice(cm[0].length);
      try {
        if (cmd === 'documentclass' || cmd === 'begin' || cmd === 'end') continue;
        if (cmd === 'akt') { actTitle = unesc(args(rest, 0, 2)[1]); continue; }
        if (cmd === 'wstep') {
          // podstawa prawna („Na podstawie art. …”) albo preambuła; w aktach bez artykułów (wyroki, uchwały) bez etykiety
          const t = args(rest, 0, 1)[0], lab = /^Na\s+podstawie\b/.test(t) ? 'Podstawa prawna' : maJednostki ? 'Preambuła' : '';
          html.push((lab ? '<div class="wstepl">' + lab + '</div>' : '') + '<div class="u wstep">' + body(t) + '</div>');
          continue;
        }
        if (cmd === 'wersja') {
          // obcojęzyczna wersja umowy międzynarodowej: zwinięta, za polskim tekstem
          const [l, t] = args(rest, 0, 2), kod = unesc(l);
          const nazwa = {en: 'angielska', fr: 'francuska', de: 'niemiecka', es: 'hiszpańska', it: 'włoska', pt: 'portugalska', ru: 'rosyjska', uk: 'ukraińska', be: 'białoruska', bg: 'bułgarska', sr: 'serbska', mk: 'macedońska', mn: 'mongolska', uz: 'uzbecka', ky: 'kirgiska', ka: 'gruzińska', hy: 'ormiańska', hi: 'hindi', si: 'syngaleska', ta: 'tamilska', km: 'khmerska', lo: 'laotańska', ko: 'koreańska'}[kod] || kod;
          html.push('<details class="wersja" lang="' + esc(kod) + '"><summary class="wstepl">Wersja ' + esc(nazwa) + '</summary><div class="u">' + body(t) + '</div></details>');
          continue;
        }
        if (HEAD[cmd]) {
          const [n, t] = args(rest, 0, 2);
          html.push('<div class="h">' + esc(HEAD[cmd]) + ' ' + sup(unesc(n)) + (t ? '<small>' + sup(unesc(t)) + '</small>' : '') + '</div>');
          continue;
        }
        if (cmd === 'naglowek') { html.push('<div class="h">' + sup(unesc(args(rest, 0, 1)[0])) + '</div>'); continue; }
        if (cmd === 'cw') {
          const [t, b] = args(rest, 0, 2);
          let k = stack.length - 1;
          while (k > 0 && stack[k].t !== CW[t]) k--;
          stack.length = Math.max(k + 1, 0);
          html.push('<div class="u cw d' + Math.max(stack.length, 1) + '">– ' + body(b) + '</div>');
          continue;
        }
        const u = UNIT[cmd];
        if (!u) continue;
        const [t, depth, lab] = u;
        let n, b;
        if (t === 'tir' || t === 'tir2') { b = args(rest, 0, 1)[0]; } else { [n, b] = args(rest, 0, 2); n = unesc(n); }
        while (stack.length && stack[stack.length - 1].depth >= depth) stack.pop();
        const parent = stack[stack.length - 1];
        if (n === undefined) { const c = parent || tirTop; c['n_' + t] = (c['n_' + t] || 0) + 1; n = String(c['n_' + t]); }
        // indeks górny w numerze: 237[15] -> 237_15 (id bez nawiasów, ale odróżnialne od art. 23715)
        stack.push({t, depth, n: n.replace(/\[([0-9a-z]+)\]/g, '_$1')});
        let key = stack.map(s => s.t + '-' + s.n).join('-').replace(/[^\w\-.]/g, '');
        if (ids[key]) key += '~' + (++ids[key]); else ids[key] = 1;
        const cls = t === 'art' ? ' art' : t === 'zal' ? ' zal' : '';
        const text = b.trim() === '\\uchylony' ? '<span class="rep">(uchylony)</span>' : body(b);
        html.push('<div class="u d' + stack.length + cls + '" id="' + esc(key) + '"><a class="ulink" href="#' + esc(key) +
          '" aria-label="Link do przepisu" title="Link do przepisu">#</a><span class="lab">' + sup(lab.replace('{}', n)) + '</span> ' + text + '</div>');
        if (stack.length === 1 && (t === 'art' || t === 'par') && !used.has(key)) { used.add(key); html.push(relBox(key, R, by)); }
      } catch (e) {
        html.push('<div class="u">' + esc(line) + '</div>');
      }
    }
    return {meta, actTitle, html: html.join(''), used};
  };

  const sideHtml = (meta, R, by, used) => {
    const h = hist[eli];
    const zr = meta['źródło'] || '';
    const zrUrl = zr.match(/^(https?:\/\/\S+)/);
    let s = '';
    // gdzie akt wisi w drzewie
    const up = (rel0.up[eli] || []).filter(u => by && by[u.eli]);
    if (up.length) {
      const co = {wyk: 'Wydany na podstawie', wyr: 'Wyrok dotyczy', now: 'Zmienia'};
      for (const r of ['wyk', 'wyr', 'now']) {
        const xs = up.filter(u => u.rel === r);
        if (xs.length) s += '<h3>' + co[r] + '</h3><ul class="plain obside">' + xs.map(u => {
          const pr = u.art ? [u.art] : (u.przepisy || []);
          return '<li>' + link(by[u.eli]) + (pr.length ? ' <span class="note">– ' + pr.map(p => unitKey(p) ? '<a href="' + BASE + '/' + u.eli + '#' + unitKey(p) + '">' + unitLabel(p) + '</a>' : unitLabel(p)).join(', ') + '</span>' : '') + '</li>';
        }).join('') + '</ul>';
      }
    }
    // powiązania bez artykułu, którego nie ma w tekście (albo bez wskazanego artykułu)
    if (R && by) {
      const wyk = R.wyk.filter(x => !used.has(x.key)), wyr = R.wyr.filter(x => !x.keys.some(k => used.has(k)));
      if (wyk.length) s += '<h3>Akty wykonawcze do przepisów spoza obecnego tekstu</h3><ul class="plain obside">' + wyk.map(x => '<li>' + (x.art ? unitLabel(x.art) + ': ' : '') + link(by[x.eli]) + '</li>').join('') + '</ul>';
      if (wyr.length) s += '<h3>Wyroki TK o przepisach spoza obecnego tekstu</h3><ul class="plain obside">' + wyr.map(x => '<li>' + link(by[x.eli]) + '</li>').join('') + '</ul>';
      if (R.now.length) s += '<h3>Nowelizacje w zbiorze</h3><ul class="plain obside">' + R.now.map(e => '<li>' + link(by[e]) + '</li>').join('') + '</ul>';
    }
    return s + '<h3>Akt</h3><ul class="plain obside">' +
      (h ? '<li><a href="/akt/' + h.s + '"><b>Pełna historia zmian →</b></a> <span class="note">' + histOpis(h) + '</span></li>' : '') +
      '<li><a href="' + isap(eli) + '" rel="noopener">Akt w ISAP (tekst urzędowy)</a></li>' +
      '<li><a href="' + gitUrl + '/blob/obecne/' + eli + '.tex" rel="noopener">Plik .tex na GitHubie</a></li>' +
      '<li><a href="' + gitUrl + '/commits/obecne/' + eli + '.tex" rel="noopener">Zmiany pliku (git log)</a></li></ul>' +
      '<h3>Źródło tekstu</h3><dl class="obdl">' +
      (meta['wariant'] ? '<dt>Wariant</dt><dd>' + esc(WARIANT[meta['wariant']] || meta['wariant']) + '</dd>' : '') +
      (meta['opracowano na podstawie'] ? '<dt>Opracowano na podstawie</dt><dd>' + esc(meta['opracowano na podstawie']) + '</dd>' : '') +
      (meta['zmiana w ELI'] ? '<dt>Zmiana w ELI</dt><dd>' + esc(fmt(meta['zmiana w ELI'].slice(0, 10))) + '</dd>' : '') +
      (zr ? '<dt>Plik</dt><dd>' + (zrUrl ? '<a href="' + esc(zrUrl[1]) + '" rel="noopener">' + esc(zrUrl[1].split('/').pop()) + '</a>' +
        esc(zr.slice(zrUrl[1].length)) : esc(zr)) + '</dd>' : '') +
      (meta['tekst'] ? '<dt>Odczyt</dt><dd>' + esc(meta['tekst']) + '</dd>' : '') + '</dl>' +
      '<p class="note">Tekst nieurzędowy, odczytany automatycznie. Wiążący jest tekst ogłoszony w ' +
      (eli.startsWith('DU') ? 'Dzienniku Ustaw' : 'Monitorze Polskim') + '. Powiązania: podstawa prawna i akty zmienione z ELI, ' +
      'przepisy i wzorce wyroków TK odczytane z sentencji (mogą być niepełne).</p>';
  };

  if (!eli) {
    title.textContent = 'Nie ma takiego aktu';
    metaEl.innerHTML = 'Adres aktu ma postać <code>' + BASE + '/DU/2024/1</code>. <a href="' + BASE + '">Spis aktów →</a>';
    return;
  }
  title.textContent = dzu(eli);
  const src = oba.dataset.src;
  const tekst = fetch(src + '/' + eli + '.tex').then(r => {
    if (r.status === 404) throw Object.assign(new Error('brak'), {missing: true});
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return r.text();
  });
  // indeks i powiązania są opcjonalne: bez nich tekst wyświetla się bez odsyłaczy
  const dane = Promise.all([loadIndex(src), loadRel(src)]).catch(() => [null, {}]);
  Promise.all([tekst, dane]).then(([tex, [ix, p]]) => {
    const by = ix && ix.by;
    let R = null;
    if (by) {
      rel0 = buildRel(p || {}, by);
      const k = rel0.kids[eli];
      if (k) R = {wyk: k.wyk, now: k.now, wz: k.wz, wyr: k.wyr.map(x => ({...x, keys: x.przepisy.map(unitKey).filter(Boolean)}))};
    }
    const {meta, actTitle, html, used} = render(tex, R, by);
    title.textContent = actTitle || dzu(eli);
    document.title = (actTitle || dzu(eli)) + ' – Prawo – Lewo';
    const r = by && relNote(rel0.kids[eli]);
    metaEl.innerHTML = esc(dzu(eli)) + (meta['typ'] ? ' · ' + esc(meta['typ']) : '') + (meta['status'] ? ' · ' + esc(meta['status']) : '') +
      (meta['wariant'] ? ' · ' + esc(WARIANT[meta['wariant']] || meta['wariant']) : '') + (r ? ' · ' + esc(r) : '');
    // okruszki: Konstytucja › ustawa › akt
    if (upEl && by) {
      const chain = [];
      let cur = eli;
      for (let i = 0; i < 4; i++) { const u = (rel0.up[cur] || [])[0]; if (!u || !by[u.eli] || chain.includes(u.eli)) break; chain.unshift(u.eli); cur = u.eli; }
      if (eli !== KONST && by[KONST] && chain[0] !== KONST) chain.unshift(KONST);
      upEl.innerHTML = chain.map(e => ' › ' + link(by[e])).join('');
    }
    side.innerHTML = sideHtml(meta, R, by, used);
    law.innerHTML = html || '<p class="empty">Ten akt nie ma tekstu w zbiorze (np. sam załącznik graficzny). Zobacz go w ISAP.</p>';
    if (location.hash) { const t = document.getElementById(decodeURIComponent(location.hash.slice(1))); if (t) t.scrollIntoView(); }
  }).catch(e => {
    title.textContent = dzu(eli);
    if (!e.missing) {
      metaEl.innerHTML = 'Nie udało się wczytać tekstu (' + esc(e.message) + '). <a href="' + gitUrl + '/blob/obecne/' + eli + '.tex">Plik na GitHubie →</a>';
      return;
    }
    const brak = () => { metaEl.innerHTML = 'Tego aktu nie ma w zbiorze: nie obowiązuje, jest jeszcze nieopublikowany w ELI albo nie ma tekstu. <a href="' + isap(eli) + '" rel="noopener">Sprawdź w ISAP →</a>'; };
    // akt uchylony albo wygasły: metryczka z uchylone.json, tekst dopiero w kolejnym etapie
    loadUch(src).then(u => {
      const a = u.by[eli];
      if (!a) return brak();
      title.textContent = a.t;
      document.title = a.t + ' – Prawo – Lewo';
      metaEl.innerHTML = esc(dzu(eli)) + ' · ' + esc(a.typ) + ' · <b class="obst">' + esc(a.st) + '</b>' + (a.o ? ' · ogłoszony ' + esc(fmt(a.o)) : '');
      const q0 = $('obqbar'); if (q0) q0.hidden = true;
      law.innerHTML = '<div class="obuch"><p><b>Ten akt nie obowiązuje</b> (status w ELI: ' + esc(a.st) + '). Lewo ma na razie jego metryczkę, bez tekstu: ' +
        'teksty uchylonych aktów i ich historię dokładamy w kolejnym etapie.</p>' +
        '<p><a class="btn" href="' + isap(eli) + '" rel="noopener">Tekst w ISAP →</a> <a class="btn ghost" href="' + BASE + '?stan=uchylone">Inne uchylone akty</a></p></div>';
      side.innerHTML = '<h3>Akt</h3><ul class="plain obside"><li><a href="' + isap(eli) + '" rel="noopener">Akt w ISAP (tekst urzędowy)</a></li>' +
        '<li><a href="https://api.sejm.gov.pl/eli/acts/' + eli + '" rel="noopener">Metryczka w API ELI</a></li></ul>' +
        '<p class="note">Stan według listy uchylonych z ' + esc(fmt(u.meta.stan || '')) + '.</p>';
    }).catch(brak);
  });
})();
