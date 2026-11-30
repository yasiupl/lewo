// Funkcja Vercel: uwaga z formularza na stronie → publiczne zgłoszenie (issue) w repozytorium na GitHubie.
// Zmienne środowiska: GITHUB_FEEDBACK_TOKEN (token z uprawnieniem Issues: Read and write do repozytorium),
// GITHUB_FEEDBACK_REPO (domyślnie yasiupl/lewo). Funkcja nie zapisuje adresu IP ani przeglądarki.
const KINDS = {
  "blad-tekstu": "Błąd w tekście ustawy",
  "blad-strony": "Błąd na stronie",
  "pomysl": "Pomysł",
  "inne": "Uwaga",
};
const recent = new Map(); // ograniczenie częstotliwości w obrębie jednej instancji funkcji

function clean(s, max) {
  return String(s || "")
    .replace(/\r/g, "")
    .replace(/@(?=\w)/g, "@​") // bez oznaczania osób na GitHubie
    .slice(0, max)
    .trim();
}

module.exports = async (req, res) => {
  if (req.method !== "POST") {
    res.setHeader("Allow", "POST");
    return res.status(405).json({ error: "tylko POST" });
  }
  const b = typeof req.body === "string" ? JSON.parse(req.body || "{}") : req.body || {};
  const message = clean(b.message, 4000);
  if (b.www) return res.status(200).json({ number: 0, url: "" }); // pole-pułapka na boty
  if (message.length < 10) return res.status(400).json({ error: "za krótka wiadomość" });
  if (typeof b.ms === "number" && b.ms < 2500) return res.status(400).json({ error: "za szybko" });

  const ip = String(req.headers["x-forwarded-for"] || "").split(",")[0].trim();
  const now = Date.now();
  const times = (recent.get(ip) || []).filter((t) => now - t < 3600e3);
  if (times.length >= 5) return res.status(429).json({ error: "za dużo zgłoszeń, spróbuj za godzinę" });
  recent.set(ip, times.concat(now));

  const token = process.env.GITHUB_FEEDBACK_TOKEN;
  const repo = process.env.GITHUB_FEEDBACK_REPO || "yasiupl/lewo";
  if (!token) return res.status(503).json({ error: "formularz nie jest jeszcze skonfigurowany" });

  const kind = KINDS[b.kind] ? b.kind : "inne";
  const page = clean(b.page, 300);
  const quote = clean(b.quote, 1000);
  const site = "https://" + (req.headers["x-forwarded-host"] || req.headers.host || "lewo-smoky.vercel.app");
  const body = [
    message,
    quote ? "\n> " + quote.replace(/\n/g, "\n> ") : "",
    page && page.startsWith("/") ? `\nStrona: ${site}${page}` : "",
    "\n---\nZgłoszenie z formularza na stronie Lewo.",
  ].join("\n");
  const title = `[${KINDS[kind]}] ${message.split("\n")[0].slice(0, 80)}`;

  async function create(labels) {
    return fetch(`https://api.github.com/repos/${repo}/issues`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
        "User-Agent": "lewo-feedback",
      },
      body: JSON.stringify({ title, body, labels }),
    });
  }
  let r = await create(["feedback", kind]);
  if (r.status === 422) r = await create([]); // etykiet nie ma, a token nie może ich założyć
  if (!r.ok) return res.status(502).json({ error: "GitHub odrzucił zgłoszenie" });
  const j = await r.json();
  return res.status(201).json({ number: j.number, url: j.html_url });
};
