// Lewo: przełącznik motywu, przekierowania starych adresów (#…), historia przepisu i wyszukiwanie w tekście.
{
  const root = document.documentElement;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const MON = ['sty', 'lut', 'mar', 'kwi', 'maj', 'cze', 'lip', 'sie', 'wrz', 'paź', 'lis', 'gru'];
  const fmt = d => d ? `${+d.slice(8, 10)} ${MON[+d.slice(5, 7) - 1]} ${d.slice(0, 4)}` : '';
  const KW = {zal: 'załącznik nr', art: 'art.', par: '§', ust: 'ust.', pkt: 'pkt', lit: 'lit.', tir: 'tiret', tir2: 'tiret'};
  const keyLabel = k => k.split('/').map(s => { const i = s.indexOf('-'); return (KW[s.slice(0, i)] || s.slice(0, i)) + ' ' + s.slice(i + 1); }).join(' ').replace(/\[([0-9a-z]+)\]/g, '^$1');
  const sup = s => esc(s).replace(/\[([0-9a-z]+)\]/g, '<sup>$1</sup>');
  const flatText = r => r ? (r.r ? '(uchylony)' : (r.x || '')) + (r.c ? ' – ' + r.c : '') : '';

  // pełna historia aktu (baza + delty) – wczytywana raz, na żądanie
  const acts = {}, states = {};
  const loadAct = src => acts[src] || (acts[src] = fetch(src).then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); }));
  const stateAt = (data, idx, src) => {
    const key = (src || '') + '@' + idx;
    if (states[key]) return states[key];
    let keys = data.base.map(([k]) => k);
    const map = new Map(data.base);
    for (let i = 1; i <= idx; i++) {
      const d = data.versions[i].delta; if (!d) continue;
      if (d.del.length) { const del = new Set(d.del); keys = keys.filter(k => !del.has(k)); d.del.forEach(k => map.delete(k)); }
      for (const [after, ks] of d.ins) {
        const set = new Set(ks); keys = keys.filter(k => !set.has(k));
        let p = after === null ? 0 : keys.indexOf(after) + 1;
        if (p === 0 && after !== null) p = keys.length;
        keys.splice(p, 0, ...ks);
      }
      for (const [k, r] of Object.entries(d.set)) map.set(k, r);
    }
    return (states[key] = {keys, map});
  };
  window.Lewo = {esc, fmt, keyLabel, sup, flatText, loadAct, stateAt};

  // diff całej ustawy: rozwijanie zwiniętych przepisów (są niezmienione, więc bierzemy je z wersji data-v)
  const row = (k, r) => `<div class="fr c"><span class="fs" aria-hidden="true"></span><span class="fk">${esc(keyLabel(k))}</span><span class="fx">${sup(flatText(r))}</span></div>`;
  const expand = btn => {
    const fd = btn.closest('.fd'), lab = btn.querySelector('span');
    btn.disabled = true; lab.textContent = 'wczytywanie…';
    return loadAct(fd.dataset.src).then(data => {
      const st = stateAt(data, +fd.dataset.v, fd.dataset.src);
      const i = st.keys.indexOf(btn.dataset.from), j = st.keys.indexOf(btn.dataset.to);
      if (i < 0 || j < i) throw new Error('nie znaleziono przepisów');
      btn.insertAdjacentHTML('afterend', st.keys.slice(i, j + 1).map(k => row(k, st.map.get(k))).join(''));
      btn.remove();
    }).catch(e => { btn.disabled = false; lab.textContent = `nie udało się wczytać (${e.message}) – spróbuj ponownie`; });
  };
  document.addEventListener('click', e => {
    const f = e.target.closest('button.fold');
    if (f) { expand(f); return; }
    const all = e.target.closest('button.unfold-all');
    if (all) {
      all.disabled = true; all.textContent = 'wczytywanie…';
      Promise.all([...all.closest('.fd').querySelectorAll('button.fold')].map(expand)).then(() => all.remove());
    }
  });

  // menu na wąskim ekranie: przycisk rozwija pasek nawigacji (zamknięty <details> chował go też na PC)
  {
    const btn = document.querySelector('[data-nav]'), nav = document.getElementById('mainnav');
    if (btn && nav) {
      const set = on => { nav.classList.toggle('on', on); btn.setAttribute('aria-expanded', on ? 'true' : 'false'); };
      btn.addEventListener('click', () => set(btn.getAttribute('aria-expanded') !== 'true'));
      document.addEventListener('click', e => { if (!e.target.closest('#mainnav, [data-nav]')) set(false); });
      addEventListener('keydown', e => { if (e.key === 'Escape') set(false); });
    }
  }

  // motyw: domyślnie jak w systemie; wybór zapamiętany w przeglądarce
  const isDark = () => root.dataset.theme ? root.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  document.addEventListener('click', e => {
    if (!e.target.closest('[data-theme-toggle]')) return;
    const t = isDark() ? 'light' : 'dark';
    root.dataset.theme = t;
    try { localStorage.setItem('lewo-theme', t); } catch (_) { /* tryb prywatny */ }
  });

  // stare adresy aplikacji jednostronicowej: /#zmiana-…, /#akt-…, /#pr-…
  if (location.pathname === '/' && location.hash.length > 1) {
    const h = decodeURIComponent(location.hash.slice(1));
    let to = null;
    if (['historia', 'pr', 'jakosc', 'o-projekcie'].includes(h)) to = '/' + h;
    else if (h.startsWith('zmiana-')) to = '/zmiana/' + h.slice(7, 19);
    else if (h.startsWith('pr-')) to = '/pr/' + h.slice(3);
    else if (h.startsWith('akt-')) {
      const m = h.slice(4).match(/^(DU-\d{4}-\d+)(?:-([0-9a-f]{7,40}))?$/);
      if (m) to = m[2] ? '/zmiana/' + m[2].slice(0, 12) : '/akt/' + m[1];
    }
    if (to) location.replace(to);
  }

  // tekst ustawy: szuflada z metadanymi przepisu – skąd pochodzi brzmienie, oś zmian, głosowanie.
  // Kliknięcie w przepis nie przewija strony: na wąskim ekranie szuflada wysuwa się od dołu.
  const law = document.getElementById('law'), lv = document.getElementById('lv'), panel = document.getElementById('unitpanel');
  const lp = document.getElementById('lp');
  if (law && lv && panel) {
    const V = JSON.parse(lv.textContent);
    const P = lp ? JSON.parse(lp.textContent) : {};
    const INIT = {'Rada Ministrów': 'projekt rządowy (Rada Ministrów)', 'posłowie': 'projekt poselski',
      'komisja sejmowa': 'projekt komisji sejmowej', 'Senat': 'projekt Senatu', 'Prezydent': 'projekt Prezydenta',
      'obywatele': 'projekt obywatelski'};
    const PRST = {merged: 'ogłoszona w Dzienniku Ustaw', changes_requested: 'zawetowana przez Prezydenta',
      superseded: 'zastąpiona innym projektem', approved: 'uchwalona, czeka na podpis', open: 'w Sejmie'};
    const dzu = e => { const [t, y, n] = e.split('/'); return `${t === 'DU' ? 'Dz.U.' : 'M.P.'} ${y} poz. ${n}`; };
    const isap = e => { const [t, y, n] = e.split('/'); return `https://isap.sejm.gov.pl/isap.nsf/DocDetails.xsp?id=W${t}${y}${String(+n).padStart(7, '0')}`; };
    const sheet = () => !matchMedia('(min-width: 1200px)').matches;
    // wersja pokazana na tej stronie: późniejsze wersje to zmiany jeszcze nieobowiązujące
    const curV = V.map((v, i) => [v, i]).filter(([v]) => v.d <= (law.dataset.from || V[0].d)).map(([, i]) => i).at(-1) ?? 0;

    // skąd pochodzi brzmienie: akt zmieniający, druk sejmowy i wnioskodawca projektu
    const source = v => {
      const out = [];
      if (v.e) out.push(`<a href="${isap(v.e)}" rel="noopener">${esc(dzu(v.e))}</a>`);
      const pr = v.p && P[v.p];
      if (pr) {
        const who = INIT[pr.i] ? ` – ${esc(INIT[pr.i])}` : '';
        const st = pr.st && pr.st !== 'merged' ? `, ${esc(PRST[pr.st] || pr.st)}` : '';
        out.push(`<a href="/pr/${esc(v.p)}" title="${esc(pr.t || '')}">druk ${esc(pr.n)}</a>${who}${st}`);
      }
      return out.join(' · ');
    };

    // głosowanie, w którym przeszła ustawa wprowadzająca to brzmienie
    const vote = v => {
      const g = v.p && P[v.p] && P[v.p].g;
      if (!g || g.y == null) return '';
      const tot = (g.y || 0) + (g.n || 0) + (g.a || 0);
      const bar = tot ? `<span class="vote" aria-hidden="true"><i class="vy" style="width:${g.y / tot * 100}%"></i>`
        + `<i class="vn" style="width:${g.n / tot * 100}%"></i><i class="va" style="width:${g.a / tot * 100}%"></i></span>` : '';
      const link = g.h ? `<a href="${esc(g.h)}">wyniki imienne →</a>` : `<a href="/pr/${esc(v.p)}">przebieg prac →</a>`;
      return `<div class="uvote"><b>${g.y}</b> za · <b>${g.n}</b> przeciw · <b>${g.a}</b> wstrzym.
        ${g.r ? `– ${esc(g.r)}` : ''}${bar}<span class="note">${esc(g.o || 'głosowanie nad ustawą')} (${fmt(g.d)})</span><br>${link}</div>`;
    };

    // oś brzmień przepisu: kropka na każdą zmianę, wypełniona to brzmienie obecne
    const timeline = (changes, curI, anchor) => {
      if (!changes.length) return '';
      const t = d => Date.parse(d + 'T00:00:00Z');
      const idx = [0, ...changes.slice().reverse()];
      const t0 = t(V[0].d), t1 = Math.max(t(V[idx[idx.length - 1]].d), t(law.dataset.from || V[0].d));
      const span = Math.max(1, t1 - t0), W = 100;
      const x = d => 2 + (t(d) - t0) / span * (W - 4);
      const dots = idx.map(i => {
        const v = V[i], cls = (i === curI ? 'cur' : (v.k === 'nowelizacja' ? '' : 'tj')) + (i > curV ? ' fut' : '');
        const title = `${fmt(v.d)} – ${v.t}`;
        return `<a href="/zmiana/${v.s}${i ? anchor : ''}"><title>${esc(title)}</title>`
          + `<circle class="${cls}" cx="${x(v.d).toFixed(2)}%" cy="22" r="5"/></a>`;
      }).join('');
      // bez viewBox: 1 jednostka = 1 piksel, więc kółka zostają kołami, a podpisy nie rozciągają się
      return `<div class="utl"><svg width="100%" height="46" role="img"
        aria-label="Oś zmian tego przepisu: ${idx.length} brzmień od ${fmt(V[0].d)}">
        <line class="ax" x1="2%" y1="22" x2="98%" y2="22"/>${dots}
        <text x="0" y="42">${V[0].d.slice(0, 4)}</text><text x="100%" y="42" text-anchor="end">${V[idx[idx.length - 1]].d.slice(0, 4)}</text>
        </svg></div>`;
    };

    // kto się na ten przepis powołuje: odesłania „o której mowa w art. …” w tej samej ustawie
    const cited = id => {
      const seen = new Map();
      for (const a of law.querySelectorAll(`a.xref[href="#${id}"]`)) {
        const u = a.closest('.u[data-k]');
        if (u && !seen.has(u.dataset.k)) seen.set(u.dataset.k, u.id || '');
      }
      if (!seen.size) return '';
      const list = [...seen].slice(0, 10).map(([k, id]) => `<a href="#${id || k.replace(/\//g, '-')}">${esc(keyLabel(k))}</a>`).join(', ');
      return `<p class="note">Powołują się na ten przepis: ${list}${seen.size > 10 ? ` i ${seen.size - 10} dalszych` : ''}.</p>`;
    };

    // brzmienia tego przepisu: wartość po każdej zmianie, z jednego przebiegu po deltach
    const unitTexts = (data, k) => {
      const out = new Map();
      let cur = new Map(data.base).get(k) ?? null;
      out.set(0, cur);
      for (let i = 1; i < data.versions.length; i++) {
        const dl = data.versions[i].delta;
        if (!dl) continue;
        let hit = false;
        if (dl.del && dl.del.includes(k)) { cur = null; hit = true; }
        if (dl.set && Object.prototype.hasOwnProperty.call(dl.set, k)) { cur = dl.set[k]; hit = true; }
        if (hit) out.set(i, cur);
      }
      return out;
    };

    const close = () => {
      panel.classList.remove('on');
      delete document.documentElement.dataset.sheet;
      law.querySelectorAll('.u.sel').forEach(x => x.classList.remove('sel'));
    };

    const show = u => {
      const L = window.LewoLink;
      const k = u.dataset.k, h = (u.dataset.h || '').split(',').filter(Boolean).map(Number);
      law.querySelectorAll('.u.sel').forEach(x => x.classList.remove('sel'));
      law.querySelectorAll(`.u[data-k="${CSS.escape(k)}"]`).forEach(x => x.classList.add('sel'));
      const all = h.filter(i => i > 0).slice().reverse();
      const changes = all.filter(i => i <= curV);           // brzmienia, które już obowiązywały
      const planned = all.filter(i => i > curV).reverse();  // zmiany jeszcze nieobowiązujące
      const n = changes.length;
      const anchor = `#${law.dataset.slug}-${L.anchor(k)}`;
      // brzmienie nadaje nowelizacja; tekst jednolity to punkt kontrolny, nie zmiana prawa
      const lastI = changes[0], realI = changes.find(i => V[i].k === 'nowelizacja');
      const line = (v, label) => `<b>${label} ${fmt(v.d)}</b><br>
        <a href="/zmiana/${v.s}${anchor}">${esc(v.t)}</a>${source(v) ? `<br><span class="note">${source(v)}</span>` : ''}`;
      let head, curI = 0;
      if (realI !== undefined) {
        curI = realI;
        const check = lastI !== realI
          ? `<br><span class="note">Sprawdzone z tekstem urzędowym: ${esc(V[lastI].t)} (${fmt(V[lastI].d)}).</span>`
          : '';
        head = `<p class="blame">${line(V[realI], 'Obecne brzmienie od')}${check}</p>${vote(V[realI])}`;
      } else if (n) {
        curI = lastI;
        head = `<p class="blame">${line(V[lastI], 'Brzmienie z tekstu jednolitego z')}<br>
          <span class="note">Żadna nowelizacja w historii Lewo nie zmieniła tego przepisu – brzmienie pochodzi
          z urzędowego tekstu jednolitego.</span></p>`;
      } else {
        head = `<p class="blame"><b>Brzmienie wyjściowe z ${fmt(V[0].d)}</b><br>
          <span class="note">Ten przepis nie zmienił się od początku historii tej ustawy w Lewo.</span></p>`;
      }
      const older = n ? `<details class="blame-all"><summary>Wszystkie brzmienia tego przepisu (${n + 1})</summary>
        <ol class="vlist bl" data-brzmienia><li class="note">Wczytuję brzmienia…</li></ol>
        <p class="note">Przy poprawce komisji API Sejmu nie podaje jej autora, a imiennych głosowań z komisji się nie publikuje.
        Widać więc wnioskodawcę projektu, nie osobę, która napisała ten przepis.</p></details>` : '';
      const soon = planned.length ? `<p class="blame plan"><b>Zmieni się od ${fmt(V[planned[0]].d)}</b><br>`
        + planned.map(i => `<a href="/zmiana/${V[i].s}${anchor}">${esc(V[i].t)}</a>`).join('<br>') + '</p>' : '';
      panel.innerHTML = `<div class="dh"><h3>${esc(keyLabel(k))}</h3>
        <button type="button" class="dclose" data-close>Zamknij</button></div>
        <div class="dbody">${head}${soon}${timeline(all, curI, anchor)}
        ${n ? `<p class="note">${n} ${n === 1 ? 'zmiana' : n < 5 ? 'zmiany' : 'zmian'} od ${fmt(V[0].d)}.</p>` : ''}
        ${cited(L.anchor(k))}
        <p class="ucopy"><button type="button" data-copy="link">Kopiuj link</button>
        <button type="button" data-copy="cite">Kopiuj cytat</button></p>${older}</div>`;
      panel.querySelectorAll('[data-copy]').forEach(b => b.addEventListener('click', () => L.copy(b.dataset.copy, [k], b)));
      panel.querySelector('[data-close]').addEventListener('click', close);
      // brzmienia doczytujemy dopiero po rozwinięciu: pełna historia ustawy to osobny plik
      const det = panel.querySelector('details.blame-all');
      if (det) det.addEventListener('toggle', () => {
        const box = det.querySelector('[data-brzmienia]');
        if (!det.open || !box || box.dataset.done) return;
        box.dataset.done = '1';
        loadAct(`/data/akty/${law.dataset.slug}.json`).then(data => {
          const texts = unitTexts(data, k);
          const idx = [...texts.keys()].filter(i => i === 0 || all.includes(i)).reverse();
          box.innerHTML = idx.map(i => {
            const v = V[i], r = texts.get(i), src = source(v);
            const body = r ? sup(flatText(r)) : '<span class="rep">(uchylony)</span>';
            const label = i === curI ? ' – obecne brzmienie' : i > curV ? ' – jeszcze nie obowiązuje'
              : i && v.k !== 'nowelizacja' ? ' – punkt kontrolny' : '';
            return `<li><a href="/zmiana/${v.s}${i ? anchor : ''}"><span class="d">${fmt(v.d)}${label}</span>${esc(v.t)}</a>
              ${src ? `<div class="note">${src}</div>` : ''}<p class="bl-t">${body}</p></li>`;
          }).join('');
        }).catch(e => {
          box.dataset.done = '';
          box.innerHTML = `<li class="note">Nie udało się wczytać brzmień (${esc(e.message)}). Zwiń i rozwiń, aby spróbować ponownie.</li>`;
        });
      });
      panel.classList.add('on');
      panel.scrollTop = 0;
      if (sheet()) {
        // arkusz zasłania dół ekranu, więc przepis ma pod sobą margines przewijania (CSS);
        // „nearest” przewija najmniej, ile trzeba – i nic, gdy przepis i tak jest widoczny
        document.documentElement.dataset.sheet = '1';
        requestAnimationFrame(() => u.scrollIntoView({block: 'nearest'}));
      }
    };
    law.addEventListener('click', e => {
      const u = e.target.closest('.u');
      if (u && !e.target.closest('a') && !e.target.closest('button') && !String(getSelection())) show(u);
    });
    addEventListener('keydown', e => { if (e.key === 'Escape' && panel.classList.contains('on')) close(); });
  }

  // wyszukiwanie w tekście (również na stronie „stan na dzień”)
  const q = document.getElementById('q');
  if (q && law) {
    let t = 0;
    q.addEventListener('input', () => {
      clearTimeout(t);
      t = setTimeout(() => {
        const s = q.value.trim().toLowerCase();
        law.querySelectorAll('.u').forEach(u => { u.hidden = !!s && !u.textContent.toLowerCase().includes(s); });
        law.querySelectorAll('.h').forEach(h => { h.hidden = !!s; });
      }, 150);
    });
  }

  // stan na dzień z formularza na stronie tekstu
  document.querySelectorAll('form[data-asof]').forEach(f => f.addEventListener('submit', e => {
    if (!f.elements.d.value) { e.preventDefault(); f.elements.d.focus(); }
  }));

  // historia zmian: filtr ustawy
  const hf = document.querySelector('[data-history-filter]');
  if (hf) {
    const list = document.getElementById('hl');
    const apply = () => {
      const v = hf.value;
      list.querySelectorAll('li[data-acts]').forEach(li => { li.hidden = !!v && !li.dataset.acts.split(' ').includes(v); });
      list.querySelectorAll('li.mh').forEach(mh => {
        let n = mh.nextElementSibling, any = false;
        while (n && !n.classList.contains('mh')) { if (!n.hidden) any = true; n = n.nextElementSibling; }
        mh.hidden = !any;
      });
    };
    hf.addEventListener('change', apply);
  }
}

// Filtr tabel: pole [data-filter="#id"] (tekst), przyciski .vf[data-for] (wartość data-v wiersza)
// i lista select[data-min-for] (najmniejsza wartość data-d wiersza). Wywołaj lewoFilters(el) po dodaniu treści.
window.lewoFilters = function (scope) {
  scope = scope || document;
  function apply(tbl) {
    var q = (tbl._q || "").toLowerCase(), f = tbl._f || "", min = tbl._min || 0, n = 0;
    if (tbl.classList.contains("board")) return applyBoard(tbl, q, f);
    tbl.querySelectorAll("tbody tr").forEach(function (tr) {
      var d = parseFloat(tr.getAttribute("data-d") || "0");
      var ok = (!q || tr.textContent.toLowerCase().indexOf(q) >= 0) &&
               (!f || (" " + (tr.getAttribute("data-v") || "") + " ").indexOf(" " + f + " ") >= 0) && (!min || d >= min);
      tr.hidden = !ok; if (ok) n++;
    });
    var c = document.querySelector('[data-count-for="#' + tbl.id + '"]');
    if (c) c.textContent = n;
  }
  // tablica kanban: filtrujemy karty [data-v] i przeliczamy licznik każdej kolumny
  function applyBoard(board, q, f) {
    var total = 0;
    board.querySelectorAll(":scope > li").forEach(function (col) {
      var n = 0;
      col.querySelectorAll("[data-v]").forEach(function (card) {
        var ok = (!q || card.textContent.toLowerCase().indexOf(q) >= 0) &&
                 (!f || (" " + (card.getAttribute("data-v") || "") + " ").indexOf(" " + f + " ") >= 0);
        card.hidden = !ok; if (ok) n++;
      });
      var c = col.querySelector(".ch .n");
      if (c) c.textContent = n;
      total += n;
    });
    var out = document.querySelector('[data-count-for="#' + board.id + '"]');
    if (out) out.textContent = total;
  }

  function table(sel) { return document.querySelector(sel); }
  scope.querySelectorAll("input[data-filter]").forEach(function (inp) {
    var tbl = table(inp.getAttribute("data-filter"));
    if (!tbl || inp._bound) return; inp._bound = 1;
    inp.addEventListener("input", function () { tbl._q = inp.value.trim(); apply(tbl); });
  });
  scope.querySelectorAll(".vf[data-for]").forEach(function (box) {
    var tbl = table(box.getAttribute("data-for"));
    if (!tbl || box._bound) return; box._bound = 1;
    box.addEventListener("click", function (e) {
      var b = e.target.closest("button");
      if (!b) return;
      box.querySelectorAll("button").forEach(function (x) { x.setAttribute("aria-pressed", x === b ? "true" : "false"); });
      tbl._f = b.getAttribute("data-f") || ""; apply(tbl);
    });
  });
  scope.querySelectorAll("select[data-min-for]").forEach(function (s) {
    var tbl = table(s.getAttribute("data-min-for"));
    if (!tbl || s._bound) return; s._bound = 1;
    var go = function () { tbl._min = parseFloat(s.value || "0"); apply(tbl); };
    s.addEventListener("change", go); go();
  });
};
document.addEventListener("DOMContentLoaded", function () { window.lewoFilters(); });

// Historia ustawy: filtr „obowiązujące prawo / projekty w Sejmie” i widok listy zamiast grafu.
// Filtr zawsze przechodzi na listę: po ukryciu części gałęzi linie torów nie odpowiadałyby wierszom.
{
  const tools = document.querySelector('[data-graph-tools]');
  const graph = document.querySelector('.graph');
  if (tools && graph) {
    const hint = document.querySelector('[data-graph-hint]');
    const view = tools.querySelector('[data-graph-view]');
    const KEY = 'lewo-graph-view';
    let filter = '';
    const rows = [...graph.querySelectorAll('li.gr[data-g]')];
    const paint = () => {
      const list = !!filter || view.getAttribute('aria-pressed') === 'true';
      graph.classList.toggle('list', list);
      view.textContent = list ? 'Pokaż graf' : 'Pokaż jako listę';
      if (hint) hint.hidden = !filter;
      rows.forEach(li => { li.hidden = !!filter && li.dataset.g !== filter; });
    };
    tools.addEventListener('click', e => {
      const b = e.target.closest('.gfilt button');
      if (b) {
        filter = b.dataset.g || '';
        tools.querySelectorAll('.gfilt button').forEach(x => x.setAttribute('aria-pressed', x === b ? 'true' : 'false'));
        if (filter) view.setAttribute('aria-pressed', 'true');
        paint();
        return;
      }
      if (e.target.closest('[data-graph-view]')) {
        const on = view.getAttribute('aria-pressed') !== 'true';
        view.setAttribute('aria-pressed', on ? 'true' : 'false');
        try { localStorage.setItem(KEY, on ? 'list' : 'graph'); } catch (_) { /* tryb prywatny */ }
        paint();
      }
    });
    let saved = null;
    try { saved = localStorage.getItem(KEY); } catch (_) { /* tryb prywatny */ }
    // na telefonie graf z kilkudziesięcioma torami jest nieczytelny – domyślnie lista
    if (saved === 'list' || (saved !== 'graph' && innerWidth <= 700)) view.setAttribute('aria-pressed', 'true');
    paint();
  }
}

// Lista ustaw: szukanie po nazwie potocznej („PIT”), tytule, pozycji Dz.U. albo adresie ELI
{
  const q = document.querySelector('input[data-act-find]');
  if (q) {
    const list = document.querySelector(q.dataset.actFind);
    const count = document.querySelector('[data-act-count]');
    const empty = document.querySelector('[data-act-empty]');
    const rows = list ? [...list.querySelectorAll('.actrow')] : [];
    const norm = s => s.toLowerCase().replace(/[.„”"']/g, ' ').replace(/\s+/g, ' ').trim();
    const apply = () => {
      const terms = norm(q.value).split(' ').filter(Boolean);
      let n = 0;
      rows.forEach(li => {
        const hay = norm(li.dataset.find || li.textContent);
        const ok = terms.every(t => hay.includes(t));
        li.hidden = !ok;
        if (ok) n++;
      });
      if (count) count.textContent = n;
      if (empty) empty.hidden = n > 0;
    };
    q.addEventListener('input', apply);
    if (q.value) apply();
  }
}

// drzewo ustaw z historią (/prawo): filtr (gdy drzewo ma własne pole) i rozwijanie
(() => {
  const q = document.querySelector('input[data-tree-find]');
  const tree = document.getElementById('drzewo');
  if (!tree) return;
  const acts = [...tree.querySelectorAll('.t-act')];
  const dirs = [...tree.querySelectorAll('.t-dir')];
  const empty = tree.querySelector('[data-tree-empty]');
  const norm = s => s.toLowerCase().replace(/[.„”"'/]/g, ' ').replace(/\s+/g, ' ').trim();
  const apply = () => {
    const terms = norm(q.value).split(' ').filter(Boolean);
    let n = 0;
    acts.forEach(li => {
      const ok = terms.every(t => norm(li.dataset.q || li.textContent).includes(t));
      li.hidden = !ok;
      if (ok) n++;
    });
    dirs.slice().reverse().forEach(d => {
      d.hidden = !d.querySelector('.t-act:not([hidden])');
      if (terms.length && !d.hidden) d.querySelector('details').open = true;
    });
    if (empty) empty.hidden = n > 0;
  };
  if (q) q.addEventListener('input', apply);
  const tog = tree.querySelector('[data-tree-toggle]');
  if (tog) tog.addEventListener('click', () => {
    const open = tog.dataset.open !== '1';
    tree.querySelectorAll('.t-act details, .t-out details').forEach(d => { d.open = open; });
    tog.dataset.open = open ? '1' : '';
    tog.textContent = open ? 'Zwiń wszystko' : 'Rozwiń wszystko';
  });
})();

// graf gałęzi prawo na stronie głównej: otwórz przewinięty do „dziś” (dwie zaplanowane zmiany nad linią)
(() => {
  const box = document.querySelector('.lgraph');
  const today = box && box.querySelector('li.today');
  if (!today) return;
  const row = today.offsetHeight || 34;
  box.scrollTop = Math.max(0, today.getBoundingClientRect().top - box.getBoundingClientRect().top - 2 * row);
})();
