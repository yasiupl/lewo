// Lewo: strona o zasadach techniki prawodawczej – rozbiór oznaczenia przepisu („art. 21 ust. 1 pkt 148 lit. a”) i link do niego.
{
  const q = document.getElementById('ztp-q'), a = document.getElementById('ztp-a'), out = document.getElementById('ztp-out');
  if (q && a && out) {
    const NAMES = {art: 'artykuł', par: 'paragraf', ust: 'ustęp', pkt: 'punkt', lit: 'litera', tir: 'tiret'};
    const WORDS = ['pierwsze', 'drugie', 'trzecie', 'czwarte', 'piąte', 'szóste', 'siódme', 'ósme', 'dziewiąte', 'dziesiąte'];
    const esc = s => String(s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
    const parse = s => {
      const parts = [], rx = /(art\.|§|ust\.|pkt|lit\.|tiret)\s*(pierwsze|drugie|trzecie|czwarte|piąte|szóste|siódme|ósme|dziewiąte|dziesiąte|[0-9]+[a-z]*|[a-z]{1,3}(?![a-ząćęłńóśźż]))/gi;
      for (const m of s.matchAll(rx)) {
        const w = m[1].toLowerCase(), t = {'art.': 'art', '§': 'par', 'ust.': 'ust', pkt: 'pkt', 'lit.': 'lit', tiret: 'tir'}[w];
        let n = m[2].toLowerCase();
        if (t === 'tir') n = String(WORDS.indexOf(n) + 1 || n);
        parts.push([t, n]);
      }
      return parts;
    };
    const show = () => {
      const p = parse(q.value);
      if (!p.length) { out.innerHTML = '<p class="note">Wpisz np. „art. 21 ust. 1 pkt 148” albo „art. 2 § 1”.</p>'; return; }
      const id = p.map(([t, n]) => `${t}-${n}`).join('-');
      const href = `/akt/${a.value}#${id}`;
      out.innerHTML = '<ol class="ztp-parts">' + p.map(([t, n], i) =>
        `<li>${'w nim '.repeat(i ? 1 : 0)}<b>${NAMES[t]} ${esc(t === 'tir' ? WORDS[n - 1] || n : n)}</b></li>`).join('') + '</ol>'
        + `<p>Link w Lewo: <a href="${esc(href)}">${esc(location.origin + href)}</a></p>`;
    };
    q.addEventListener('input', show);
    a.addEventListener('change', show);
    show();
  }
}
