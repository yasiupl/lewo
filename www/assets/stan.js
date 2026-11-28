// Lewo: tekst ustawy na wybrany dzień, składany w przeglądarce z pełnej historii (data/akty/<akt>.json).
{
  const law = document.getElementById('law');
  const form = document.querySelector('form[data-asof-page]');
  if (law && form && law.dataset.src) {
    const {esc, fmt} = window.Lewo || {esc: s => s, fmt: s => s};
    const info = document.getElementById('asinfo');
    const sup = s => esc(s).replace(/\[([0-9a-z]+)\]/g, '<sup>$1</sup>');
    const LBL = {zal: n => `Załącznik nr ${n}`, art: n => `Art. ${n}.`, par: n => `§ ${n}.`, ust: n => `${n}.`, pkt: n => `${n})`, lit: n => `${n})`, tir: () => '–', tir2: () => '– –'};
    let data = null;
    const load = () => data ? Promise.resolve(data) : fetch(law.dataset.src).then(r => { if (!r.ok) throw new Error(r.status); return r.json(); }).then(d => (data = d));
    const stateAt = idx => {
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
      return {keys, map};
    };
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
      let s = `${h}<div class="u d${k.split('/').length} ${r.t === 'art' ? 'art' : r.t === 'zal' ? 'zal' : ''}" data-k="${esc(k)}"><span class="lab">${sup((LBL[r.t] || (n => n))(r.n))}</span> ${body}</div>`;
      if (r.c) s += `<div class="u cw d${k.split('/').length}">– ${text(r.c)}</div>`;
      return s;
    };
    const render = d => {
      law.innerHTML = '<p class="empty">Wczytywanie historii ustawy…</p>';
      load().then(() => {
        const idx = data.versions.map((v, i) => [v, i]).filter(([v]) => v.date <= d).map(([, i]) => i).at(-1);
        if (idx === undefined) { law.innerHTML = `<p class="empty">Historia tej ustawy zaczyna się ${fmt(data.versions[0].date)}.</p>`; return; }
        const v = data.versions[idx], st = stateAt(idx);
        info.innerHTML = `Stan na ${fmt(d)}: wersja z ${fmt(v.date)} – <a href="/zmiana/${v.sha.slice(0, 12)}">${esc(v.subject)}</a>.`;
        law.innerHTML = st.keys.map(k => unit(k, st.map.get(k))).join('');
        document.title = `Stan na ${fmt(d)} – ${document.title.split(' – ').slice(-2).join(' – ')}`;
      }).catch(e => { law.innerHTML = `<p class="empty">Nie udało się wczytać danych (${esc(e.message)}).</p>`; });
    };
    const fromUrl = () => new URLSearchParams(location.search).get('d') || (location.hash.match(/^#(\d{4}-\d{2}-\d{2})$/) || [])[1];
    form.addEventListener('submit', e => {
      e.preventDefault();
      const d = form.elements.d.value; if (!d) return;
      history.replaceState(null, '', `?d=${d}`);
      render(d);
    });
    const d0 = fromUrl();
    if (d0) { form.elements.d.value = d0; render(d0); }
  }
}
