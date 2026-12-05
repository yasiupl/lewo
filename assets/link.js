// Lewo: stałe linki do przepisów (jak w LEX i na GitHubie).
// #art-21-ust-1-pkt-148 – jeden przepis; #art-21-ust-1..art-21-ust-3 – zakres; stare #u-art-21/ust-1 też działają.
{
  const law = document.getElementById('law');
  const MON = ['stycznia', 'lutego', 'marca', 'kwietnia', 'maja', 'czerwca', 'lipca', 'sierpnia', 'września', 'października', 'listopada', 'grudnia'];
  const KW = {zal: 'załącznik nr', art: 'art.', par: '§', ust: 'ust.', pkt: 'pkt', lit: 'lit.', tir: 'tiret', tir2: 'podwójne tiret'};
  const anchor = k => k.replace(/\//g, '-');
  const label = k => k.split('/').map(s => { const i = s.indexOf('-'); return (KW[s.slice(0, i)] || s.slice(0, i)) + ' ' + s.slice(i + 1); }).join(' ');
  const longDate = d => d ? `${+d.slice(8, 10)} ${MON[+d.slice(5, 7) - 1]} ${d.slice(0, 4)} r.` : '';
  // tytuł ustawy w dopełniaczu: „Ustawa z dnia …” → „ustawy z dnia …”
  const actGen = t => (t || '').replace(/^Ustawa\b/, 'ustawy').replace(/ - /g, ' – ');
  const toast = (msg, el) => {
    let t = document.getElementById('lewo-toast');
    if (!t) { t = Object.assign(document.createElement('div'), {id: 'lewo-toast', role: 'status'}); t.className = 'toast'; document.body.append(t); }
    t.textContent = msg; t.classList.add('on');
    clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove('on'), 1800);
    if (el) { el.classList.add('done'); setTimeout(() => el.classList.remove('done'), 1200); }
  };
  const write = async (text, el, msg) => {
    try { await navigator.clipboard.writeText(text); toast(msg, el); }
    catch (_) { window.prompt('Skopiuj:', text); }
    window.plausible?.('Kopiuj', {props: {co: msg}});
  };
  const units = () => law ? [...law.querySelectorAll('.u[data-k]')] : [];
  const keysOf = h => {
    let s = decodeURIComponent(h.replace(/^#/, ''));
    if (!s) return null;
    if (s.startsWith('u-')) s = s.slice(2).replace(/\//g, '-');   // stary format kotwic
    const [a, b] = s.split('..');
    return b ? [a, b] : [a];
  };
  const url = ids => {
    const u = new URL(location.href);
    u.hash = ids.length > 1 && ids[0] !== ids[1] ? `${ids[0]}..${ids[1]}` : ids[0];
    return u.toString();
  };
  const when = () => law?.dataset.asof ? ` (brzmienie na dzień ${longDate(law.dataset.asof)})`
    : law?.dataset.from ? ` (brzmienie obowiązujące od ${longDate(law.dataset.from)})` : '';
  const textOf = k => units().filter(u => u.dataset.k === k).map(u => u.textContent.replace(/^#/, '').trim()).join(' ');
  const copy = (what, keys, el) => {
    const ids = keys.map(anchor);
    if (what === 'link') return write(url(ids), el, 'Skopiowano link do przepisu');
    const lab = keys.length > 1 && keys[0] !== keys[1] ? `${label(keys[0])}–${label(keys[1])}` : label(keys[0]);
    const title = actGen(law?.dataset.title);
    let body = '';
    if (keys.length === 1 || keys[0] === keys[1]) body = `„${textOf(keys[0]).replace(/\s+/g, ' ')}”\n`;
    write(`${body}${lab} ${title}${when()}\n${url(ids)}`, el, 'Skopiowano cytat');
  };
  // podświetlenie i przewinięcie do przepisu (lub zakresu)
  const apply = (scroll = true) => {
    if (!law) return;
    law.querySelectorAll('.u.hl').forEach(x => x.classList.remove('hl', 'hl0'));
    const ks = keysOf(location.hash);
    if (!ks) return;
    const all = units(), ids = all.map(u => anchor(u.dataset.k));
    let i = ids.indexOf(ks[0]);
    if (i < 0) {
      // przepis nie istnieje w tej wersji – spróbuj nadrzędnego (np. uchylony punkt → artykuł)
      const parts = ks[0].split('-');
      for (let n = parts.length - 2; n >= 2 && i < 0; n -= 2) i = ids.indexOf(parts.slice(0, n).join('-'));
      if (i < 0) return;
    }
    let j = ks[1] ? ids.lastIndexOf(ks[1]) : i;
    if (j < 0) j = i;
    if (j < i) [i, j] = [j, i];
    // jednostka obejmuje też swoje podjednostki (art. 21 → wszystkie jego ustępy i punkty)
    const pre = all[j].dataset.k + '/';
    while (j + 1 < all.length && (all[j + 1].dataset.k.startsWith(pre) || all[j + 1].dataset.k === all[j].dataset.k)) j++;
    for (let n = i; n <= j; n++) all[n].classList.add('hl');
    all[i].classList.add('hl0');
    if (scroll) all[i].scrollIntoView({block: i === j ? 'center' : 'start'});
  };
  let last = null;
  if (law) {
    law.addEventListener('click', e => {
      const a = e.target.closest('a.ulink');
      if (!a) return;
      e.preventDefault();
      const k = a.closest('.u').dataset.k;
      const ks = e.shiftKey && last ? (units().findIndex(u => u.dataset.k === last) <= units().findIndex(u => u.dataset.k === k) ? [last, k] : [k, last]) : [k];
      if (!e.shiftKey) last = k;
      history.replaceState(null, '', url(ks.map(anchor)));
      apply(false);
      copy('link', ks, a);
    });
    law.addEventListener('lewo:rendered', () => apply());
    addEventListener('hashchange', () => apply());
    if (law.querySelector('.u')) apply();
  }
  // odesłania w tekście („o której mowa w art. 21 ust. 1 pkt 148”) → link do przepisu tej samej ustawy
  const N = '(\\d+[a-z]{0,3})', L = '([a-z]{1,3})';
  let RX = null;
  try { RX = new RegExp(`(?<![\\p{L}\\d])(?:art\\.\\s*${N}(?:\\s+ust\\.\\s*${N})?(?:\\s+pkt\\s*${N})?(?:\\s+lit\\.\\s*${L}(?![\\p{L}]))?`
    + `|ust\\.\\s*${N}(?:\\s+pkt\\s*${N})?(?:\\s+lit\\.\\s*${L}(?![\\p{L}]))?|pkt\\s*${N}(?:\\s+lit\\.\\s*${L}(?![\\p{L}]))?|lit\\.\\s*${L}(?![\\p{L}]))`, 'gu'); } catch (_) { /* starsza przeglądarka bez lookbehind */ }
  const OTHER = /^[\s\d,.;–\-a-ząćęłńóśźż§()]{0,30}?\b(?:ustaw|kodeks|Kodeks|rozporządz|dyrektyw|Dyrektyw|Konstytuc|ordynac|Ordynac|traktat|Traktat|umow|konwenc|decyzj|regulamin|Dz\.\s?U)/u;
  const SAME = /^[\s\d,.;–\-a-ząćęłńóśźż§()]{0,30}?\b(?:tej|niniejszej) ustaw/u;
  const segs = k => k.split('/');
  const resolve = (m, k) => {
    const [, a, u1, p1, l1, u2, p2, l2, p3, l3, l4] = m;
    const cur = segs(k), cut = t => { const i = cur.findIndex(s => t.includes(s.split('-')[0])); return i < 0 ? cur : cur.slice(0, i); };
    if (cur[0].startsWith('zal') && !a) return null;
    let out;
    if (a) out = [`art-${a}`, u1 && `ust-${u1}`, p1 && `pkt-${p1}`, l1 && `lit-${l1}`];
    else if (u2) out = [cur[0], `ust-${u2}`, p2 && `pkt-${p2}`, l2 && `lit-${l2}`];
    else if (p3) out = [...cut(['pkt', 'lit', 'tir', 'tir2']), `pkt-${p3}`, l3 && `lit-${l3}`];
    else out = [...cut(['lit', 'tir', 'tir2']), `lit-${l4}`];
    return out.filter(Boolean).join('-');
  };
  const xrefs = () => {
    if (!law || !RX || law.dataset.xref === law.dataset.asof + law.childElementCount) return;
    law.dataset.xref = law.dataset.asof + law.childElementCount;
    const has = new Set(units().map(u => u.id).filter(Boolean));
    for (const u of law.querySelectorAll('.u[data-k]')) {
      const k = u.dataset.k, own = anchor(k);
      const walker = document.createTreeWalker(u, NodeFilter.SHOW_TEXT, {acceptNode: n =>
        n.parentElement.closest('.lab, a, sup, .h') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT});
      const nodes = [];
      while (walker.nextNode()) nodes.push(walker.currentNode);
      for (const node of nodes) {
        const t = node.nodeValue;
        if (!/(art\.|ust\.|pkt|lit\.)/.test(t)) continue;
        const frag = document.createDocumentFragment();
        let last = 0, hit = false;
        for (const m of t.matchAll(RX)) {
          const after = t.slice(m.index + m[0].length, m.index + m[0].length + 60);
          if (OTHER.test(after) && !SAME.test(after)) continue;
          const id = resolve(m, k);
          if (!id || id === own || !has.has(id)) continue;
          frag.append(t.slice(last, m.index));
          const a = Object.assign(document.createElement('a'), {href: '#' + id, className: 'xref', textContent: m[0]});
          frag.append(a);
          last = m.index + m[0].length; hit = true;
        }
        if (hit) { frag.append(t.slice(last)); node.replaceWith(frag); }
      }
    }
  };
  // podgląd przepisu: najechanie myszą, a na dotyku tapnięcie (bez hovera nie ma jak pokazać dymka)
  let tip = null;
  const hideTip = () => { tip?.remove(); tip = null; };
  const showTip = (a, tap = false) => {
    const id = a.getAttribute('href').slice(1), tgt = document.getElementById(id);
    if (!tgt) return false;
    hideTip();
    let txt = units().filter(u => u.dataset.k === tgt.dataset.k).map(u => u.textContent.replace(/^#/, '').trim()).join(' ');
    if (txt.length > 600) txt = txt.slice(0, 600).replace(/\s\S*$/, '') + ' …';
    tip = Object.assign(document.createElement('div'), {className: tap ? 'xtip tap' : 'xtip', role: 'tooltip'});
    tip.innerHTML = '<b></b><div></div>';
    tip.children[0].textContent = label(tgt.dataset.k);
    tip.children[1].textContent = txt;
    if (tap) {
      const act = document.createElement('div');
      act.className = 'xact';
      act.innerHTML = `<a href="#${id}">Przejdź do przepisu →</a><button type="button" data-xclose>Zamknij</button>`;
      act.querySelector('[data-xclose]').addEventListener('click', hideTip);
      act.querySelector('a').addEventListener('click', hideTip);
      tip.append(act);
    }
    document.body.append(tip);
    const r = a.getBoundingClientRect(), w = Math.min(460, innerWidth - 24);
    tip.style.width = w + 'px';
    tip.style.left = Math.max(12, Math.min(r.left + scrollX, scrollX + innerWidth - w - 12)) + 'px';
    const below = r.bottom + 8 + tip.offsetHeight < innerHeight;
    tip.style.top = (below ? r.bottom + scrollY + 8 : r.top + scrollY - tip.offsetHeight - 8) + 'px';
    return true;
  };
  if (law) {
    law.addEventListener('mouseover', e => { const a = e.target.closest('a.xref'); if (a) showTip(a); });
    law.addEventListener('mouseout', e => { if (e.target.closest('a.xref') && !tip?.classList.contains('tap')) hideTip(); });
    law.addEventListener('click', e => {
      const a = e.target.closest('a.xref');
      if (!a) return;
      if (matchMedia('(hover: none)').matches && !tip?.classList.contains('tap') && showTip(a, true)) e.preventDefault();
      else hideTip();
      window.plausible?.('Odesłanie');
    });
    document.addEventListener('click', e => {
      if (tip?.classList.contains('tap') && !e.target.closest('.xtip, a.xref')) hideTip();
    });
    law.addEventListener('lewo:rendered', xrefs);
    if (law.querySelector('.u')) (window.requestIdleCallback || setTimeout)(xrefs);
  }

  window.LewoLink = {anchor, label, copy, apply};
}
