// Lewo: przełącznik motywu, przekierowania starych adresów (#…), historia przepisu i wyszukiwanie w tekście.
{
  const root = document.documentElement;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const MON = ['sty', 'lut', 'mar', 'kwi', 'maj', 'cze', 'lip', 'sie', 'wrz', 'paź', 'lis', 'gru'];
  const fmt = d => d ? `${+d.slice(8, 10)} ${MON[+d.slice(5, 7) - 1]} ${d.slice(0, 4)}` : '';
  const KW = {zal: 'załącznik nr', art: 'art.', par: '§', ust: 'ust.', pkt: 'pkt', lit: 'lit.', tir: 'tiret', tir2: 'tiret'};
  const keyLabel = k => k.split('/').map(s => { const i = s.indexOf('-'); return (KW[s.slice(0, i)] || s.slice(0, i)) + ' ' + s.slice(i + 1); }).join(' ').replace(/\[([0-9a-z]+)\]/g, '^$1');
  window.Lewo = {esc, fmt, keyLabel};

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

  // tekst ustawy: historia przepisu po kliknięciu (dane wersji osadzone w stronie)
  const law = document.getElementById('law'), lv = document.getElementById('lv'), panel = document.getElementById('unitpanel');
  if (law && lv && panel) {
    const V = JSON.parse(lv.textContent);
    const show = u => {
      const k = u.dataset.k, h = (u.dataset.h || '').split(',').filter(Boolean).map(Number);
      law.querySelectorAll('.u.sel').forEach(x => x.classList.remove('sel'));
      law.querySelectorAll(`.u[data-k="${CSS.escape(k)}"]`).forEach(x => x.classList.add('sel'));
      const items = h.slice().reverse().map(i => {
        const [sha, date, subject] = V[i];
        const what = i === 0 ? 'brzmienie wyjściowe' : esc(subject);
        return `<li><a href="/zmiana/${sha}${i ? '#u-' + encodeURIComponent(k) : ''}"><span class="d">${fmt(date)}</span>${what}</a></li>`;
      }).join('');
      const n = h.filter(i => i > 0).length;
      panel.innerHTML = `<div class="panel unitp"><h3>Historia: ${esc(keyLabel(k))}</h3>
        <p class="note">${n ? `${n} ${n === 1 ? 'zmiana' : n < 5 ? 'zmiany' : 'zmian'} od ${fmt(V[0][1])}.` : `Bez zmian od ${fmt(V[0][1])}.`}
        <button type="button" data-close>Zamknij</button></p>${items ? `<ol class="vlist">${items}</ol>` : ''}</div>`;
      panel.querySelector('[data-close]').addEventListener('click', () => { panel.innerHTML = ''; law.querySelectorAll('.u.sel').forEach(x => x.classList.remove('sel')); });
      panel.scrollIntoView({block: 'nearest'});
    };
    law.addEventListener('click', e => { const u = e.target.closest('.u'); if (u && !e.target.closest('a')) show(u); });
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
