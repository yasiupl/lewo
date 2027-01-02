// Lewo: tekst ustawy na wybrany dzień, składany w przeglądarce z pełnej historii (data/akty/<akt>.json).
{
  const law = document.getElementById('law');
  const form = document.querySelector('form[data-asof-page]');
  if (law && form && law.dataset.src) {
    const {esc, fmt, sup, loadAct, stateAt} = window.Lewo;
    const info = document.getElementById('asinfo');
    const LBL = {zal: n => `Załącznik nr ${n}`, art: n => `Art. ${n}.`, par: n => `§ ${n}.`, ust: n => `${n}.`, pkt: n => `${n})`, lit: n => `${n})`, tir: () => '–', tir2: () => '– –'};
    let data = null;
    const load = () => loadAct(law.dataset.src).then(d => (data = d));
    const text = x => {
      let out = '', rows = [];
      const flush = () => { if (rows.length) { out += '<div class="scroll"><table>' + rows.map(r => '<tr>' + r.map(c => `<td>${sup(c)}</td>`).join('') + '</tr>').join('') + '</table></div>'; rows = []; } };
      for (const l of String(x || '').split('\n')) { if (l.startsWith('|')) rows.push(l.replace(/^\||\|$/g, '').split('|').map(s => s.trim())); else { flush(); out += (out ? ' ' : '') + sup(l); } }
      flush(); return out;
    };
    const unit = (k, r) => {
      let h = '';
      for (const hd of r.h || []) { const [a, b] = hd.split(' | '); h += `<div class="h">${esc(a)}${b ? `<small>${esc(b)}</small>` : ''}</div>`; }
      const body = r.r ? '<span class="rep">(uchylony)</span>' : text(r.x);
      const a = esc(k.replace(/\//g, '-'));
      let s = `${h}<div class="u d${k.split('/').length} ${r.t === 'art' ? 'art' : r.t === 'zal' ? 'zal' : ''}" id="${a}" data-k="${esc(k)}"><a class="ulink" href="#${a}" aria-label="Link do przepisu" title="Link do przepisu (Shift: zakres)">#</a><span class="lab">${sup((LBL[r.t] || (n => n))(r.n))}</span> ${body}</div>`;
      if (r.c) s += `<div class="u cw d${k.split('/').length}" data-k="${esc(k)}">– ${text(r.c)}</div>`;
      return s;
    };
    const render = d => {
      law.innerHTML = '<p class="empty">Wczytywanie historii ustawy…</p>';
      load().then(() => {
        const idx = data.versions.map((v, i) => [v, i]).filter(([v]) => v.date <= d).map(([, i]) => i).at(-1);
        if (idx === undefined) { law.innerHTML = `<p class="empty">Historia tej ustawy zaczyna się ${fmt(data.versions[0].date)}.</p>`; return; }
        const v = data.versions[idx], st = stateAt(data, idx, law.dataset.src);
        info.innerHTML = `Stan na ${fmt(d)}: wersja z ${fmt(v.date)} – <a href="/zmiana/${v.sha.slice(0, 12)}">${esc(v.subject)}</a>.`;
        law.innerHTML = st.keys.map(k => unit(k, st.map.get(k))).join('');
        law.dataset.asof = d;
        law.dispatchEvent(new Event('lewo:rendered'));
        document.title = `Stan na ${fmt(d)} – ${document.title.split(' – ').slice(-2).join(' – ')}`;
      }).catch(e => { law.innerHTML = `<p class="empty">Nie udało się wczytać danych (${esc(e.message)}).</p>`; });
    };
    const fromUrl = () => new URLSearchParams(location.search).get('d') || (location.hash.match(/^#(\d{4}-\d{2}-\d{2})$/) || [])[1];
    form.addEventListener('submit', e => {
      e.preventDefault();
      const d = form.elements.d.value; if (!d) return;
      history.replaceState(null, '', `?d=${d}${/^#\d{4}-/.test(location.hash) ? '' : location.hash}`);
      render(d);
    });
    const d0 = fromUrl();
    if (d0) { form.elements.d.value = d0; render(d0); }
  }
}
