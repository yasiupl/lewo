import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from lewo.parser import AmendmentParser, parse_address
from lewo.tree import parse_act, parse_units, render, split_glued
from lewo.apply import apply_all, _replace_inflected
from lewo.model import OpKind, Unit
from lewo import latex
from lewo.entry import parse_entry
from lewo.textify import html_to_lines
from lewo.versions import norm_cmp

FX = pathlib.Path(__file__).resolve().parent / "fixtures"
HEAD = "Art. 1. W ustawie z dnia 1 stycznia 2000 r. o testach (Dz. U. z 2026 r. poz. 1) wprowadza się następujące zmiany:\n"


def ops_of(body):
    p = AmendmentParser()
    act = p.parse(HEAD + body)
    return (list(act.targets.values()) or [[]])[0], p.unparsed


# ---------------------------------------------------------------- parser
def test_address_nested():
    a = parse_address("w art. 30h w ust. 1 w pkt 2 lit. a wyrazy")
    assert str(a.addr) == "art. 30h ust. 1 pkt 2 lit. a" and a.rest == "wyrazy"


def test_replace_words_ellipsis():
    ops, _ = ops_of("1) w art. 5 w ust. 2 wyrazy „A” zastępuje się wyrazami „B”, a wyrazy „C” – wyrazami „D”;\n")
    assert [(o.old, o.new) for o in ops] == [("A", "B"), ("C", "D")]


def test_multi_target_resolved_in_context():
    ops, _ = ops_of("1) w art. 24:\na) w ust. 5 pkt 7 i 7a otrzymują brzmienie:\n„7) a;\n7a) b;”;\n")
    assert [str(o.target) for o in ops] == ["art. 24 ust. 5 pkt 7", "art. 24 ust. 5 pkt 7a"]


def test_insert_range_with_letter_suffix():
    ops, _ = ops_of("1) po art. 52zj dodaje się art. 52zk–52zn w brzmieniu:\n„Art. 52zk. A.\nArt. 52zl. B.\nArt. 52zm. C.\nArt. 52zn. D.”;\n")
    assert [str(s) for s in ops[0].new_units] == ["art. 52zk", "art. 52zl", "art. 52zm", "art. 52zn"]


def test_repeal_list_and_postpositive():
    ops, _ = ops_of("1) w art. 10 uchyla się ust. 3 i 4;\n2) w art. 11 ust. 2 uchyla się;\n")
    assert [str(o.target) for o in ops] == ["art. 10 ust. 3", "art. 10 ust. 4", "art. 11 ust. 2"]


def test_scopes():
    ops, _ = ops_of("1) w art. 21 w ust. 1 w pkt 23c we wprowadzeniu do wyliczenia po wyrazach „X” dodaje się wyrazy „Y”;\n"
                    "2) w art. 23ze w ust. 4 zdanie pierwsze otrzymuje brzmienie:\n„Nowe zdanie.”;\n"
                    "3) w art. 9 w ust. 1 dodaje się zdanie drugie w brzmieniu: „Drugie.”;\n")
    assert [o.scope for o in ops] == ["wprowadzenie do wyliczenia", "zdanie pierwsze", "na końcu"]


def test_many_places_inflected():
    ops, _ = ops_of("1) użyte w art. 13 w ust. 2 i 4, w art. 26 w ust. 1-3, w różnym przypadku, wyrazy „Polski Komitet Paraolimpijski” "
                    "zastępuje się użytymi w odpowiednim przypadku wyrazami „Polski Komitet Paralimpijski”;\n")
    assert [str(o.target) for o in ops] == ["art. 13 ust. 2", "art. 13 ust. 4", "art. 26 ust. 1", "art. 26 ust. 2", "art. 26 ust. 3"]
    assert all(o.all_forms for o in ops)


def test_renumber_then_add():
    ops, _ = ops_of("1) w art. 45ba dotychczasową treść oznacza się jako ust. 1 i dodaje się ust. 2 w brzmieniu:\n„2. Nowy.”;\n")
    assert [o.kind for o in ops] == [OpKind.RENUMBER, OpKind.INSERT_UNIT]
    root = parse_act("Art. 45ba. Treść.\n")
    new, res = apply_all(root, ops)
    assert all(r.status == "ok" for r in res)
    assert "1. Treść." in render(new) and "2. Nowy." in render(new)


def test_druk_2288():
    p = AmendmentParser()
    act = p.parse((FX / "druk2288_fragment.txt").read_text(encoding="utf-8"))
    (key, ops), = act.targets.items()
    assert "Dz. U. z 2025 r. poz. 111" in key
    assert [(o.kind.value, str(o.target)) for o in ops][:3] == [
        ("repeal_unit", "art. 70 § 6 pkt 1"), ("replace_punct", "art. 70 § 6 pkt 6"), ("insert_unit", "art. 70 § 6")]


# ---------------------------------------------------------------- aplikator
def test_idempotent_apply():
    root = parse_act("Art. 1. 1. Tekst 5%.\n2. (uchylony)\n")
    ops, _ = ops_of("1) w art. 1 w ust. 1 wyrazy „4%” zastępuje się wyrazami „5%”;\n2) w art. 1 uchyla się ust. 2;\n")
    _, res = apply_all(root, ops)
    assert [r.status for r in res] == ["skip", "skip"]


def test_inflection():
    u = Unit(seg=None, text="członka Polskiego Komitetu Paraolimpijskiego")
    assert _replace_inflected(u, "Polski Komitet Paraolimpijski", "Polski Komitet Paralimpijski") == 1
    assert u.text == "członka Polskiego Komitetu Paralimpijskiego"


def test_sentence_scope():
    base = parse_act((FX / "ryczalt_tj_2025_843_fragment.txt").read_text(encoding="utf-8"))
    ops, _ = ops_of("1) w art. 6 w ust. 6 w zdaniu pierwszym wyrazy „2 000 000 euro” zastępuje się wyrazami „250 000 euro”;\n")
    new, res = apply_all(base, ops)
    assert res[0].status == "ok" and "nie przekroczyły kwoty 250 000 euro. Od roku" in render(new)


def test_glued_units_split():
    root = parse_act("Art. 22. 6bc. Pierwszy. 6c. Drugi ustęp. 6d. Trzeci.\n")
    split_glued(root)
    assert [c.seg.num for c in root.children[0].children] == ["6bc", "6c", "6d"]


def test_glued_articles_split():
    root = Unit(seg=None)
    root.children = parse_units(["Art. 36. (uchylony)Art. 37. (uchylony) Art. 38. 1. Płatnicy.", "2. Drugi."])
    assert [str(c.seg) for c in root.children] == ["art. 36", "art. 37", "art. 38"]
    assert [str(c.seg) for c in root.children[2].children] == ["ust. 1", "ust. 2"]


# ---------------------------------------------------------------- wejście w życie
def test_entry_exceptions():
    r = parse_entry(["Art. 9. Ustawa wchodzi w życie z dniem 1 stycznia 2022 r., z wyjątkiem:",
                     "1) art. 1 pkt 39 lit. b i pkt 63 lit. c, art. 7 pkt 3, które wchodzą w życie z dniem 1 stycznia 2023 r.;",
                     "2) art. 6, które wchodzą w życie z dniem następującym po dniu ogłoszenia."], "2021-11-15")
    assert r.main == "2022-01-01"
    assert r.date_for("Art. 1 pkt 39 lit. b tiret drugie")[0] == "2023-01-01"
    assert r.date_for("Art. 1 pkt 39 lit. a")[0] == "2022-01-01"
    assert r.date_for("Art. 6")[0] == "2021-11-16"


def test_entry_relative():
    assert parse_entry(["Art. 5. Ustawa wchodzi w życie po upływie 14 dni od dnia ogłoszenia."], "2024-03-01").main == "2024-03-16"
    assert parse_entry(["Art. 9. Ustawa wchodzi w życie pierwszego dnia miesiąca następującego po upływie 4 miesięcy od dnia ogłoszenia."], "2024-06-10").main == "2024-11-01"


# ---------------------------------------------------------------- formaty
def test_latex_roundtrip():
    src = ("Rozdział 6 | Podstawa obliczenia\nArt. 27. 1. Skala {x} 12% & więcej_\n| a | b |\n| c | d |\n"
           "2. Wylicz:\n1) jeden,\n2) dwa\n@cw[ust] wspólna;\nArt. 22[1]. (uchylony)\n")
    root = parse_act(src)
    tex = latex.render(root, "DU/1/1", "Test")
    back, meta = latex.parse(tex)
    assert render(back) == render(root) and meta["eli"] == "DU/1/1"
    assert r"\rozdzial{6}{Podstawa obliczenia}" in tex and r"\cw{ust}" in tex and r"\art{22[1]}{\uchylony}" in tex


def test_html_cite_and_tail():
    html = """<div class="block"><div class="unit unit_arti" data-id="arti_1"><h3>Art. 1.</h3><div class="unit-inner">
      <div data-template="xText">W <span class="pro-lexlink">ustawie z dnia 1 stycznia 2000 r. o testach</span> <span class="xHidden"> (<a>Dz. U. z 2026 r. poz. 1</a>, z późn. zm.)</span> w art. 5 ust. 2 otrzymuje brzmienie: </div>
      <div class="cite-box"><div class="qmark-opn">„</div><div class="cite-body">
        <div class="unit unit_pass" data-id="pass_2"><h3>2.</h3><div class="unit-inner"><div data-template="xText">Nowy:</div>
          <div class="unit unit_pint" data-id="pint_1"><h3>1)</h3><div class="unit-inner"><div data-template="xText">a,</div></div></div>
          <div data-template="xText">– wspólna.</div></div></div>
      </div><div class="qmark-cls">”</div></div><div class="trailer">.</div></div></div></div>"""
    lines = html_to_lines(html)
    assert lines[0].startswith("Art. 1. W ustawie z dnia 1 stycznia 2000 r. o testach (Dz. U. z 2026 r. poz. 1, z późn. zm.) w art. 5")
    p = AmendmentParser()
    act = p.parse("\n".join(lines))
    op = list(act.targets.values())[0][0]
    assert op.kind == OpKind.REPLACE_UNIT and str(op.target) == "art. 5 ust. 2"
    root = parse_act("Art. 5. 1. A.\n2. B.\n")
    new, res = apply_all(root, [op])
    assert res[0].status == "ok" and "wspólna" in render(new)


def test_html_branch_is_division():
    """W HTML t.j. z ELI dział to „unit_bran” – nagłówek nie może przepaść (inaczej „w dziale III …” nie trafia)."""
    html = """<div class="block"><div class="unit unit_bran with-title" data-id="bran_III"><h3><P>Dział&nbsp;III</P>
      <P><B><SPAN CLASS="pro-title-unit">Pojazdy</SPAN></B></P></h3><div class="unit-inner">
      <div data-template="xText"><B>Przepis wstępny</B></div>
      <div class="unit unit_chpt with-title" data-id="chpt_1a"><h3><P>Rozdział&nbsp;1a</P><P><SPAN CLASS="pro-title-unit">Homologacja</SPAN></P></h3>
      <div class="unit-inner"><div class="unit unit_arti" data-id="arti_70a"><h3>Art. 70a.</h3><div class="unit-inner">
      <div data-template="xText">Tekst.</div></div></div></div></div></div></div></div>"""
    lines = html_to_lines(html)
    assert lines[:2] == ["DZIAŁ III | Pojazdy Przepis wstępny", "Rozdział 1a | Homologacja"]


def test_norm_cmp_ignores_editorial():
    a = "ustawy (Dz. U. z 2022 r. poz. 1083 i 1260) lub solidar-nościową 4 %"
    b = "ustawy (Dz. U. z 2023 r. poz. 875) lub solidarnościową 4%"
    assert norm_cmp(a) == norm_cmp(b)


# ---------------------------------------------------------------- strona: delty wersji
def _apply_delta_like_js(keys, m, d):
    """Lustro funkcji stateAt z www/index.html."""
    if d["del"]:
        dels = set(d["del"])
        keys = [k for k in keys if k not in dels]
        for k in d["del"]:
            m.pop(k, None)
    for after, ks in d["ins"]:
        s = set(ks)
        keys = [k for k in keys if k not in s]
        pos = 0 if after is None else (keys.index(after) + 1 if after in keys else len(keys))
        keys[pos:pos] = ks
    m.update(d["set"])
    return keys, m


def test_site_delta_roundtrip():
    import random
    from lewo.site import delta
    rnd = random.Random(7)
    cur = [(f"art-{i}", {"x": f"t{i}"}) for i in range(40)]
    keys, m = [k for k, _ in cur], dict(cur)
    for step in range(60):
        nxt = list(cur)
        for _ in range(rnd.randint(1, 4)):
            op = rnd.choice(["ins", "del", "mod", "move"])
            if op == "ins":
                nxt.insert(rnd.randint(0, len(nxt)), (f"new-{step}-{rnd.random():.6f}", {"x": "n"}))
            elif op == "del" and len(nxt) > 5:
                nxt.pop(rnd.randrange(len(nxt)))
            elif op == "mod":
                i = rnd.randrange(len(nxt)); nxt[i] = (nxt[i][0], {"x": f"m{step}"})
            elif op == "move" and len(nxt) > 5:
                it = nxt.pop(rnd.randrange(len(nxt))); nxt.insert(rnd.randrange(len(nxt)), it)
        d = delta(cur, nxt)
        keys, m = _apply_delta_like_js(keys, m, d)
        assert keys == [k for k, _ in nxt] and all(m[k] == r for k, r in nxt)
        cur = nxt


def test_polish_letters_in_numbering():
    from lewo.apply import _sort_key
    root = parse_act("Art. 15. 1l. A.\n1m. C.\n")
    ops, _ = ops_of("1) w art. 15 po ust. 1l dodaje się ust. 1ł w brzmieniu:\n„1ł. B.”;\n")
    new, res = apply_all(root, ops)
    assert res[0].status == "ok" and [c.seg.num for c in new.children[0].children] == ["1l", "1ł", "1m"]
    assert sorted(["1m", "1ł", "1l", "1"], key=_sort_key) == ["1", "1l", "1ł", "1m"]


def test_never_wipe_whole_act():
    ops, unparsed = ops_of("1) w załączniku nr 3 uchyla się poz. 10;\n")
    assert not [o for o in ops if o.kind == OpKind.REPEAL_UNIT and not o.target.segs]
    from lewo.model import Operation, Address
    root = parse_act("Art. 1. Tekst.\n")
    new, res = apply_all(root, [Operation(OpKind.REPEAL_UNIT, target=Address())])
    assert res[0].status == "conflict" and "Tekst." in render(new)


def test_html_parts_and_annexes():
    html = """<div class="part" id="_001"><h2 class="part">Treść obwieszczenia</h2><div class="block">
        <div class="unit unit_pass" data-id="pass_1"><h3>1.</h3><div class="unit-inner"><div data-template="xText">Obwieszczenie.</div></div></div></div></div>
      <div class="part" id="_002"><h2 class="part">Załącznik - Tekst jednolity ustawy</h2><div class="block">
        <div class="unit unit_arti" data-id="arti_1"><h3>Art. 1.</h3><div class="unit-inner"><div data-template="xText">Treść.</div></div></div></div></div>
      <div class="part" id="_003"><h2 class="part"><span>Załącznik nr 1</span> - Wykaz wyrobów</h2><div class="block">
        <div data-template="xText">Część I.</div></div></div>"""
    root = Unit(seg=None)
    root.children = parse_units(html_to_lines(html, obwieszczenie=True))
    assert [str(c.seg) for c in root.children] == ["art. 1", "załącznik nr 1"]
    assert root.children[1].text.startswith("Wykaz wyrobów")
    tex = latex.render(root, "DU/1/1", "T")
    assert r"\zalacznik{1}" in tex and render(latex.parse(tex)[0]) == render(root)


def test_git_without_identity(tmp_path, monkeypatch):
    """Commit i notatka działają na czystej maszynie (CI) bez user.name/user.email."""
    import subprocess
    from lewo.build import Git
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(k, raising=False)
    repo = tmp_path / "r"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    g = Git(repo)
    (repo / "a.tex").write_text("x\n")
    sha = g.commit("m", "2024-01-01", "Sejm")
    g.note(sha, {"k": 1})
    assert '"k": 1' in g.run("notes", "--ref=lewo", "show", sha)
    assert g.run("log", "-1", "--format=%cI", "refs/notes/lewo").startswith("2024-01-01")


def test_git_commit_before_1970(tmp_path, monkeypatch):
    """Baza z 1965 r. (KRO): git nie przyjmuje dat sprzed 1970, więc data idzie do trailera."""
    import subprocess
    from lewo.build import Git
    from lewo.dump import _dates
    from lewo.site import trailers
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    repo = tmp_path / "r"
    subprocess.run(["git", "init", "-q", "-b", "prawo", str(repo)], check=True)
    g = Git(repo)
    (repo / "a.tex").write_text("x\n")
    g.commit("Baza: tekst ogłoszony\n\nELI: DU/1964/59\nTyp: tekst-ogloszony\nAkty: DU/1964/59\n", "1965-01-01", "D")
    (repo / "a.tex").write_text("y\n")
    g.commit("Zmiana\n\nELI: DU/1991/1\nAkty: DU/1964/59\n", "1991-12-01", "D")
    first = g.run("log", "-1", "--format=%B", "HEAD~1")
    assert trailers(first)["Data-zdarzenia"] == "1965-01-01" and trailers(first)["Akty"] == "DU/1964/59"
    assert g.run("log", "--reverse", "--format=%ad", "--date=short").split()[0] == "1970-01-01"
    assert _dates(repo, "log", "prawo", "--", "a.tex") == ["1991-12-01", "1965-01-01"]


def test_insert_chapter_in_order():
    ops, unp = ops_of("1) w dziale XIII po rozdziale 1c dodaje się rozdział 1ca w brzmieniu:\n"
                      "„Rozdział 1ca\nPrzepisy epizodyczne\nArt. 145ka. Treść.”.\n")
    assert not unp and [str(s) for s in ops[0].new_units] == ["art. 145ka"]
    root = parse_act("Art. 145k. A.\nArt. 145l. B.\n@zal 1 | Wykaz\n")
    root, res = apply_all(root, ops)
    assert [r.status for r in res] == ["ok"]
    assert [str(c.seg) for c in root.children] == ["art. 145k", "art. 145ka", "art. 145l", "załącznik nr 1"]
    assert root.children[1].heading and root.children[1].heading[0].startswith("Rozdział 1ca")


def test_glued_article_inside_paragraph_and_adjacent_labels():
    """CIT Dz.U. 2022 poz. 2587: art. 26 sklejony z ust. 1 art. 25a; etykiety '1. 2.' tuż obok siebie."""
    root = parse_act("Art. 25a. 1. Tekst o art. 22 ust. 1. 2. Przepis ust. 1 stosuje się. Art. 26. 1. Osoby prawne.\n"
                     "1a. Dalej.\n")
    split_glued(root)
    assert [str(c.seg) for c in root.children] == ["art. 25a", "art. 26"]
    assert [str(c.seg) for c in root.children[0].children] == ["ust. 1", "ust. 2"]
    assert root.children[0].children[0].text == "Tekst o art. 22 ust. 1."
    assert [str(c.seg) for c in root.children[1].children] == ["ust. 1", "ust. 1a"]


def test_address_range_ordinal_and_preposition():
    ops, _ = ops_of("1) w art. 15 w ust. 1h pkt 2-4 otrzymują brzmienie:\n„2) a;\n3) b;\n4) c;”;\n"
                    "2) w art. 12 w ust. 4 w pkt 15 w lit. c w tiret drugim skreśla się wyraz „sekurytyzowanych”;\n")
    assert [str(o.target) for o in ops] == ["art. 15 ust. 1h pkt 2", "art. 15 ust. 1h pkt 3", "art. 15 ust. 1h pkt 4",
                                            "art. 12 ust. 4 pkt 15 lit. c tiret 2"]
    a = parse_address("w lit. d w tiret pierwszym, w ust. 15 wyrazy")
    assert str(a.addr) == "lit. d tiret 1" and not a.multi
    assert [str(x) for x in parse_address("w art. 5 lit. u i w otrzymują").multi] == ["art. 5 lit. u", "art. 5 lit. w"]


def test_entry_scope_refers_to_amended_act():
    """Polski Ład (Dz.U. 2021 poz. 2105) art. 89 pkt 5: „§ 2” i „w zakresie art. 20zw” to jednostki Ordynacji."""
    r = parse_entry(["Art. 1. W ustawie … wprowadza się następujące zmiany:", "1) po art. 20zu dodaje się art. 20zw w brzmieniu:",
                     "„Art. 20zw. Treść.", "Art. 20zx. Treść.”;", "Art. 2. W ustawie …", "Art. 7. W ustawie …",
                     "Art. 89. Ustawa wchodzi w życie z dniem 1 stycznia 2022 r., z wyjątkiem:",
                     "5) art. 7 pkt 7 w zakresie art. 20zu § 4, art. 20zw § 2 zdanie drugie i art. 20zx § 2, "
                     "które wchodzą w życie z dniem 1 stycznia 2024 r."], "2021-11-23")
    assert r.date_for("Art. 2 pkt 54")[0] == "2022-01-01"
    assert r.date_for("Art. 7 pkt 7")[0] == "2024-01-01"


def test_more_formulas():
    ops, unp = ops_of("1) w art. 5 w ust. 3 skreśla się zdanie drugie,\n"
                      "2) w art. 5 w ust. 2 wprowadzenie do wyliczenia otrzymuje brzmienie: „Jeżeli:”,\n"
                      "3) w art. 63 w ust. 1 i w ust. 3 wyrazy „A” zastępuje się wyrazami „B”;\n"
                      "4) w art. 61 w:\na) ust. 1 po wyrazach „ust. 1 pkt 1” skreśla się wyrazy „i 2”,\nb) ust. 2 uchyla się;\n"
                      "5) tytuł rozdziału 5 otrzymuje brzmienie:\n„Nowy tytuł”;\n")
    assert not unp
    assert [(o.kind.value, str(o.target), o.scope) for o in ops] == [
        ("delete_text", "art. 5 ust. 3", "zdanie drugie"),
        ("replace_unit", "art. 5 ust. 2", "wprowadzenie do wyliczenia"),
        ("replace_text", "art. 63 ust. 1", None), ("replace_text", "art. 63 ust. 3", None),
        ("replace_text", "art. 61 ust. 1", None), ("repeal_unit", "art. 61 ust. 2", None),
        ("replace_text", "(akt)", "tytuł Rozdział 5")]
    root = parse_act("Rozdział 5\nStary tytuł\nArt. 61. 1. Według ust. 1 pkt 1 i 2 stosuje się.\n2. B.\n")
    root, res = apply_all(root, ops[4:])
    assert [r.status for r in res] == ["ok", "ok", "ok"], [r.message for r in res]
    assert root.children[0].children[0].text == "Według ust. 1 pkt 1 stosuje się."
    assert root.children[0].heading == ["Rozdział 5 | Nowy tytuł"]


def test_replace_in_many_places_without_uzyte():
    ops, unp = ops_of("1) w art. 52zo w ust. 1 we wprowadzeniu do wyliczenia i w ust. 2 oraz w art. 52zp–52zr wyrazy "
                      "„2025 r.” zastępuje się wyrazami „2026 r.”;\n"
                      "2) w art. 10 w ust. 1 w pkt 2 w lit. c i w pkt 3 w lit. a wyrazy „A” zastępuje się wyrazami „B”;\n")
    assert not unp
    assert [str(o.target) for o in ops] == ["art. 52zo ust. 1", "art. 52zo ust. 2", "art. 52zp", "art. 52zq", "art. 52zr",
                                            "art. 10 ust. 1 pkt 2 lit. c", "art. 10 ust. 1 pkt 3 lit. a"]


def test_shared_sie_and_repeated_words():
    ops, unp = ops_of("1) w art. 5 w ust. 6a w pkt 2 kropkę zastępuje się średnikiem i dodaje pkt 3 w brzmieniu:\n„3) c.”;\n"
                      "2) w art. 227a w ust. 1 w pkt 9 dwukrotnie użyte wyrazy „A” zastępuje się wyrazami „B”;\n")
    assert not unp
    assert [(o.kind.value, str(o.target)) for o in ops] == [
        ("replace_punct", "art. 5 ust. 6a pkt 2"), ("insert_unit", "art. 5 ust. 6a"),
        ("replace_text", "art. 227a ust. 1 pkt 9")]


def test_branch_graph_order_and_lanes():
    """Tor procesu: etapy nad wersją bazową (nawet z tą samą datą), scalenie nad ostatnim etapem; dwa tory nakładające się w czasie w osobnych kolumnach."""
    from lewo import graph as G
    main = [G.Node(f"m{i}", d, None, f"v{i}", "") for i, d in enumerate(["2026-01-01", "2026-03-01", "2026-06-01", "2027-01-01"])]
    extra = {"a0": G.Node("a0", "2026-03-01", "A", "projekt", "", kind="stage"),
             "a1": G.Node("a1", "2026-04-01", "A", "podpis", "", kind="stage"),
             "b0": G.Node("b0", "2026-03-15", "B", "projekt", "", kind="stage"),
             "b1": G.Node("b1", "2026-05-01", "B", "weto", "", kind="veto")}
    lanes = [G.Lane("A", "merged", "A", ["a0", "a1"], "m1", "m2"), G.Lane("B", "changes_requested", "B", ["b0", "b1"], "m1", None)]
    g = G.build(main, lanes, extra, today="2026-11-28")
    r = g["row"]
    assert r["m2"] < r["a1"] < r["a0"] < r["m1"] and r["b1"] < r["b0"] < r["m1"]
    assert r["m3"] < r["today"] < r["m2"]
    assert {ln.col for ln in g["lanes"]} == {1, 2}
    svg, width = G.svg(g)
    assert svg.startswith("<svg") and width > 0


def test_print_footnote_and_page_numbers_removed():
    from lewo.pr import RX_PRINT_NOTE, RX_PAGE_NO
    s = ("ogłaszanego przez Narodowy Bank Polski na Zmiany tekstu jednolitego wymienionej ustawy zostały ogłoszone w Dz. U. "
         "z 2026 r. poz. 779, 846, 912, 1123, 1287 i 1371. 4 ostatni dzień roboczy")
    assert RX_PRINT_NOTE.sub("", s) == "ogłaszanego przez Narodowy Bank Polski na ostatni dzień roboczy"
    assert RX_PAGE_NO.match("– 2 –") and not RX_PAGE_NO.match("2) za miesiące")


# ---------------------------------------------------------------- reguły ogólne (§ 87 ust. 3, § 88, § 91 ZTP)

def _ops(body):
    from lewo.parser import AmendmentParser
    text = ("Art. 1. W ustawie z dnia 1 stycznia 2000 r. o testach (Dz. U. z 2024 r. poz. 1) wprowadza się "
            "następujące zmiany:\n" + body + "\nArt. 2. Ustawa wchodzi w życie po upływie 14 dni od dnia ogłoszenia.\n")
    p = AmendmentParser()
    act = p.parse(text, "t")
    return [o for ops in act.targets.values() for o in ops], p.unparsed


def test_fragment_rule_variants():
    ops, unp = _ops("1) w art. 4 po wyrazach „X” dodaje się przecinek;\n"
                    "2) w art. 5 w pkt 3 na końcu dodaje się przecinek i wyraz „lub” oraz dodaje się pkt 4 w brzmieniu:\n„4) czwarty”;\n"
                    "3) w art. 7 w ust. 1 średniki zastępuje się przecinkami, w pkt 2 skreśla się kropkę;\n"
                    "4) w art. 13 wyrazy „X” zastępuje się wyrazami: „Y”;\n"
                    "5) w art. 12 po wyrazach „P” skreśla się wyrazy „Q”;")
    assert not unp
    got = [(o.rule, o.kind.value, str(o.target), o.old, o.new) for o in ops]
    assert ("zmiana_fragmentu", "insert_text", "art. 4", "X", ",") in got
    assert ("zmiana_fragmentu", "insert_text", "art. 5 pkt 3", None, ", lub") in got
    assert ("zmiana_fragmentu", "replace_punct", "art. 7 ust. 1 pkt 2", ".", "") in got
    assert ("zmiana_fragmentu", "replace_text", "art. 13", "X", "Y") in got
    assert ("zmiana_fragmentu", "replace_text", "art. 12", "P Q", "P") in got


def test_many_places_delete_and_title_scope():
    ops, unp = _ops("1) skreśla się użyte w art. 9 w ust. 1 i 2 oraz w art. 10 wyrazy „stare”;\n"
                    "2) tytuł rozdziału 3 otrzymuje brzmienie: „Nowy tytuł”;\n"
                    "3) w art. 8 ust. 1 skreśla się zdanie pierwsze i drugie;")
    assert not unp
    dels = [str(o.target) for o in ops if o.rule == "zmiana_wielu_miejsc"]
    assert dels == ["art. 9 ust. 1", "art. 9 ust. 2", "art. 10"]
    assert any(o.scope == "tytuł Rozdział 3" and o.new == "Nowy tytuł" for o in ops)
    assert [o.scope for o in ops if o.rule == "zmiana_zdania"] == ["zdanie drugie", "zdanie pierwsze"]


def test_append_at_end():
    from lewo.apply import append_at_end
    assert append_at_end("podatku.", ", z zastrzeżeniem ust. 2") == "podatku, z zastrzeżeniem ust. 2."
    assert append_at_end("ust. 1", ", lub") == "ust. 1, lub"
    assert append_at_end("ust. 1,", "lub") == "ust. 1, lub"


def test_nested_amendment_patch():
    """§ 91 ZTP: ustawa B zmienia punkt ustawy A, zanim A weszła w życie."""
    from lewo import nested
    from lewo.parser import AmendmentParser
    a_lines = ["Art. 1. W ustawie z dnia 1 stycznia 2000 r. o testach (Dz. U. z 2024 r. poz. 1) wprowadza się następujące zmiany:",
               "1) po art. 5 dodaje się art. 5a w brzmieniu:",
               "„Art. 5a. 1. Stary tekst.",
               "2. Drugi ustęp.”;",
               "2) w art. 6 wyrazy „a” zastępuje się wyrazami „b”.",
               "Art. 2. Ustawa wchodzi w życie z dniem 1 lipca 2024 r."]
    b_text = ("Art. 1. W ustawie z dnia 2 lutego 2023 r. o zmianie ustawy o testach (Dz. U. poz. 77) wprowadza się następujące zmiany:\n"
              "1) w art. 1:\n"
              "a) w pkt 1, w art. 5a ust. 1 otrzymuje brzmienie:\n„1. Nowy tekst.”,\n"
              "b) uchyla się pkt 2;\n"
              "2) w art. 2 wyrazy „1 lipca 2024 r.” zastępuje się wyrazami „1 lutego 2026 r.”.\n"
              "Art. 2. Ustawa wchodzi w życie z dniem następującym po dniu ogłoszenia.\n")
    act = AmendmentParser().parse(b_text, "t")
    ops = [o for k, os_ in act.targets.items() if nested._targets_act(k, "DU/2023/77", "2024") for o in os_]
    assert len(ops) == 3
    out, done, failed = nested.apply_ops(a_lines, ops)
    assert done == 3 and not failed
    text = "\n".join(out)
    assert "1. Nowy tekst." in text and "Drugi ustęp" in text and "Stary" not in text
    assert "w art. 6" not in text and "1 lutego 2026 r." in text


def test_repeal_chapter_within_division():
    from lewo.apply import apply_all
    from lewo.tree import parse_act, render
    ops, unp = _ops("1) w dziale II uchyla się rozdział 3a;")
    assert not unp and ops[0].scope == "DZIAŁ II/Rozdział 3a"
    root = parse_act("DZIAŁ I | A\nRozdział 3a | X\nArt. 1. Jeden.\nDZIAŁ II | B\nRozdział 3a | Y\nArt. 2. Dwa.\n"
                     "Rozdział 4 | Z\nArt. 3. Trzy.")
    out, res = apply_all(root, ops)
    assert res[0].status == "ok"
    txt = render(out)
    assert "Art. 1. Jeden." in txt and "Art. 2. (uchylony)" in txt and "Art. 3. Trzy." in txt


def test_repeal_chapter_range():
    """„w dziale III uchyla się rozdziały 1a-1c” (PoRD, Dz.U. 2023 poz. 919): cały zakres, nic poza nim."""
    from lewo.apply import apply_all
    from lewo.tree import parse_act, render
    ops, unp = _ops("1) w dziale III uchyla się rozdziały 1a–1c;")
    assert not unp and len(ops) == 1
    root = parse_act("DZIAŁ II | A\nRozdział 1a | Obcy\nArt. 1. Jeden.\nDZIAŁ III | B\nRozdział 1 | X\nArt. 2. Dwa.\n"
                     "Rozdział 1a | Homologacja\nArt. 3. Trzy.\nRozdział 1b | Y\nArt. 4. Cztery.\n"
                     "Rozdział 1c | Z\nArt. 5. Pięć.\nRozdział 2 | W\nArt. 6. Sześć.\nDZIAŁ IV | C\nArt. 7. Siedem.")
    out, res = apply_all(root, ops)
    assert res[0].status == "ok", res[0].message
    txt = render(out)
    for keep in ("Art. 1. Jeden.", "Art. 2. Dwa.", "Art. 6. Sześć.", "Art. 7. Siedem."):
        assert keep in txt
    for gone in ("Art. 3. (uchylony)", "Art. 4. (uchylony)", "Art. 5. (uchylony)"):
        assert gone in txt


def test_clean_drops_keyword_placeholder():
    from lewo.textify import clean
    assert clean("Opłata stanowi dochód budżetu państwa. [Słowa kluczowe]") == "Opłata stanowi dochód budżetu państwa."


def test_entry_exception_limited_to_scope():
    """„art. 2 w zakresie art. 16j ust. 12” – wyjątek obejmuje tylko zmiany art. 16j ust. 12 aktu zmienianego."""
    from lewo.model import Address, Seg, UnitType
    r = parse_entry(["Art. 1. W ustawie …", "Art. 2. W ustawie …",
                     "Art. 4. Ustawa wchodzi w życie z dniem 1 stycznia 2024 r., z wyjątkiem art. 1 w zakresie art. 22j ust. 12 "
                     "i art. 2 w zakresie art. 16j ust. 12, które wchodzą w życie z dniem następującym po dniu ogłoszenia."],
                    "2023-09-04")
    a = lambda *p: Address(tuple(Seg(t, n) for t, n in p))
    assert r.date_for("Art. 2 pkt 3", a((UnitType.ART, "16j"), (UnitType.UST, "7")))[0] == "2024-01-01"
    assert r.date_for("Art. 2 pkt 3", a((UnitType.ART, "16j"), (UnitType.UST, "12")))[0] == "2023-09-05"


def test_renumber_keeps_enumeration():
    from lewo.apply import apply_all
    from lewo.tree import parse_act, render
    ops, unp = _ops("1) w art. 117 dotychczasową treść oznacza się jako ust. 1 i dodaje się ust. 2 w brzmieniu:\n„2. Drugi.”;")
    assert not unp
    root = parse_act("Art. 117. Kto:\n1) jeden,\n2) dwa\n– podlega karze.")
    out, res = apply_all(root, ops)
    assert [x.status for x in res] == ["ok", "ok"]
    txt = render(out)
    assert "Art. 117. 1. Kto:" in txt and "2. Drugi." in txt and "1) jeden," in txt


def test_obwieszczenie_cut_at_signature():
    from lewo.build import strip_obwieszczenie
    lines = ["OBWIESZCZENIE", "2. … nie obejmuje:", "1) art. 15 ustawy …, który stanowi:",
             "Art. 15. Ustawa wchodzi w życie … „”", "Marszałek Sejmu: X USTAWA z dnia 1 stycznia 2000 r. o testach",
             "DZIAŁ I Przepisy ogólne", "Art. 1. Treść."]
    assert strip_obwieszczenie(lines)[0] == "DZIAŁ I Przepisy ogólne"


def test_old_text_matches_updated_citation():
    """Ustawa zmieniająca cytuje „(Dz. U. z 2023 r. poz. 883)”, t.j. ma już „(Dz. U. z 2024 r. poz. 120)”."""
    from lewo.apply import _replace_in_unit
    from lewo.model import Unit
    u = Unit(seg=None, text="kapitał, o którym mowa w ustawie o kapitale (Dz. U. z 2024 r. poz. 120), oraz zasiłek, ust. 4–4b")
    assert _replace_in_unit(u, "kapitał, o którym mowa w ustawie o kapitale (Dz. U. z 2023 r. poz. 883), ", "")[0] == 1
    assert _replace_in_unit(u, "ust. 4-4b", "ust. 4–4c")[0] == 1
    assert u.text == "oraz zasiłek, ust. 4–4c"


# ---------------------------------------------------------------- analiza procesów (legis)

def _proc(stages, **kw):
    return {"term": 10, "number": "1", "title": kw.pop("title", "Poselski projekt ustawy o zmianie ustawy o czymś"),
            "stages": stages, **kw}


def test_state_waiting_for_first_reading():
    from lewo import legis
    p = _proc([{"stageType": "Start", "date": "2024-01-10"},
               {"stageType": "ReadingReferral", "date": "2024-02-01", "stageName": "Skierowano do I czytania na posiedzeniu Sejmu"}])
    assert legis.state(p) == ("i_czytanie", "2024-02-01")
    assert legis.closure(p) is None
    assert legis.plenary_first_reading(p)
    assert legis.state(p, asof="2024-01-20") == ("skierowanie", "2024-01-10")


def test_passed_by_sejm_is_not_closed_until_signed():
    """Etap „Uchwalono” to uchwalenie przez Sejm. Weto bez rozpatrzenia zatrzymuje ustawę."""
    from lewo import legis
    base = [{"stageType": "Start", "date": "2025-03-01"},
            {"stageType": "SejmReading", "date": "2025-06-25", "stageName": "III czytanie na posiedzeniu Sejmu"},
            {"stageType": "SenatePosition", "date": "2025-07-17", "position": "nie wniósł poprawek"},
            {"stageType": "ToPresident", "date": "2025-07-20"}, {"stageType": "End", "stageName": "Uchwalono"}]
    assert legis.closure(_proc(base)) is None
    assert legis.state(_proc(base))[0] == "prezydent"
    vetoed = base + [{"stageType": "Veto", "date": "2025-08-08"}]
    assert legis.state(_proc(vetoed)) == ("weto", "2025-08-08")
    upheld = vetoed + [{"stageType": "PresidentMotionConsideration", "date": "2025-09-10", "decision": "nie uchwalona ponownie"}]
    assert legis.closure(_proc(upheld))[0] == "weto_utrzymane"
    signed = base + [{"stageType": "PresidentSignature", "date": "2025-08-01"}]
    assert legis.closure(_proc(signed)) == ("uchwalona", "2025-08-01")


def test_senate_amendments_wait_for_sejm():
    from lewo import legis
    p = _proc([{"stageType": "Start", "date": "2025-01-01"},
               {"stageType": "SejmReading", "date": "2025-02-01", "stageName": "III czytanie na posiedzeniu Sejmu"},
               {"stageType": "SenatePosition", "date": "2025-02-20", "position": "wniósł poprawki"}])
    assert legis.state(p) == ("poprawki_senatu", "2025-02-20")


def test_initiator_from_title():
    from lewo import sejm
    assert sejm.initiator("Rządowy projekt ustawy o zmianie ustawy o VAT") == "Rada Ministrów"
    assert sejm.initiator("Przedstawiony przez Prezydenta RP projekt ustawy o …") == "Prezydent"
    assert sejm.initiator("Obywatelski projekt ustawy o …") == "obywatele"
    assert sejm.initiator("Komisyjny projekt ustawy o …") == "komisja sejmowa"


def test_citizen_deadline():
    from lewo import legis
    p = _proc([{"stageType": "Start", "date": "2024-01-31"}], title="Obywatelski projekt ustawy o czymś")
    assert legis.citizen_deadline(p, "2023-11-13") == "2024-04-30"
    p["comments"] = "Na podstawie art. 4. ust. 3 ustawy o wykonywaniu inicjatywy ustawodawczej przez obywateli"
    assert legis.citizen_deadline(p, "2023-11-13") == "2024-05-13"


def test_office_holder_same_day_change():
    from lewo import legis
    lst = [{"kto": "A", "od": "2015-08-06", "do": "2025-08-05"}, {"kto": "B", "od": "2025-08-06"}]
    assert legis.holder(lst, "2025-08-05")["kto"] == "A"
    assert legis.holder(lst, "2025-08-06")["kto"] == "B"
    assert legis.holder(lst, "2014-01-01") is None


def test_prints_in_voting_title():
    from lewo import sejm
    assert sejm._prints_in("Sprawozdanie Komisji (druki nr 1234, 1250 i 1260-A)") == {"1234", "1250", "1260-A"}


def test_graph_survives_lane_base_newer_than_merge():
    """Tor z bazą nowszą niż wersja scalenia tworzy cykl; graf ma powstać ze wszystkimi węzłami."""
    from lewo import graph as G
    main = [G.Node(f"m{i}", f"2020-0{i + 1}-01", None, f"v{i}", "#") for i in range(3)]
    extra = {"p0": G.Node("p0", "2020-02-15", "k", "druk", "#", kind="commit")}
    g = G.build(main, [G.Lane("k", "merged", "t", ["p0"], "m2", "m0")], extra, "2026-01-01")
    assert {"m0", "m1", "m2", "p0"} <= set(g["row"])


def test_anchor_and_key_votes():
    from lewo import render as R
    assert R.anchor_id("art-21/ust-1/pkt-148") == "art-21-ust-1-pkt-148"
    assert R.is_key_vote({"topic": "głosowanie nad całością projektu.", "description": "całość projektu ustawy"})
    assert R.is_key_vote({"topic": "wniosek o odrzucenie projektu w pierwszym czytaniu."})
    assert R.is_key_vote({"topic": "wniosek o ponowne uchwalenie ustawy"})
    assert not R.is_key_vote({"topic": "poprawka 3", "description": ""})
    assert not R.is_key_vote({"topic": "Wniosek o przerwę"})
    assert R.plural(1, "a", "b", "c") == "a" and R.plural(3, "a", "b", "c") == "b" and R.plural(12, "a", "b", "c") == "c"


def test_atom_feed_ids_stable_and_future_hidden():
    from lewo import feeds
    import xml.etree.ElementTree as ET
    es = [{"id": "tag:x,2026:dzu/DU/2026/1", "date": "2026-01-02", "title": "A & B", "link": "/zmiana/abc",
           "summary": "s", "acts": [], "category": "zmiana ustawy"},
          {"id": "tag:x,2026:dzu/DU/2027/1", "date": "2027-01-02", "title": "przyszła", "link": "/zmiana/def",
           "summary": "s", "acts": [], "category": "zmiana ustawy"}]
    xml = feeds.atom("T", "/feed.xml", es, "https://x", "2026-06-01")
    root = ET.fromstring(xml)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    ents = root.findall("a:entry", ns)
    assert len(ents) == 1 and ents[0].find("a:id", ns).text == "tag:x,2026:dzu/DU/2026/1"
    assert ents[0].find("a:title", ns).text == "A & B"
    assert feeds.short_title("Ustawa z dnia 26 lipca 1991 r. o podatku dochodowym od osób fizycznych") == "ustawa o podatku dochodowym od osób fizycznych"
    assert feeds.short_title("Ustawa z dnia 23 kwietnia 1964 r. - Kodeks cywilny") == "Kodeks cywilny"


# ---------------------------------------------------------------- serwer MCP (dane dla narzędzi AI)
def _mcp_data(tmp_path):
    """Mała strona z danymi: dwie wersje ustawy i jeden projekt."""
    import json
    from lewo import mcp
    (tmp_path / "data" / "akty").mkdir(parents=True)
    (tmp_path / "data" / "pr").mkdir(parents=True)
    index = {"generated": "2026-12-03T10:00:00+00:00", "today": "2026-12-03", "start": "1991-11-25",
             "acts": [{"eli": "DU/1991/350", "slug": "DU-1991-350", "title": "Ustawa z dnia 26 lipca 1991 r. o podatku dochodowym od osób fizycznych",
                       "versions": 3, "first": "1992-01-01", "last": "2026-01-01", "future": 1,
                       "checkpoints": [{"date": "2026-01-01", "eli": "DU/2026/1", "score": 0.991, "mismatch": 2, "units": 230}]}],
             "commits": [], "prs": []}
    (tmp_path / "data" / "index.json").write_text(json.dumps(index), encoding="utf-8")
    act = {"eli": "DU/1991/350", "title": index["acts"][0]["title"],
           "base": [["art-1", {"t": "art", "n": "1", "x": "Ustawa reguluje opodatkowanie."}],
                    ["art-2", {"t": "art", "n": "2", "x": "Stawka wynosi 17 %."}]],
           "versions": [
               {"sha": "a" * 40, "date": "1992-01-01", "subject": "Baza", "kind": "tekst-jednolity", "eli": None, "pr": None, "delta": None},
               {"sha": "b" * 40, "date": "2026-01-01", "subject": "Dz.U. 2026 poz. 1: o zmianie ustawy", "kind": "nowelizacja",
                "eli": "DU/2026/1", "pr": "10-100",
                "delta": {"del": [], "ins": [[None, ["art-0"]]], "set": {"art-2": {"t": "art", "n": "2", "x": "Stawka wynosi 12 %."}}}},
               {"sha": "c" * 40, "date": "2027-01-01", "subject": "Dz.U. 2026 poz. 9: przyszła zmiana", "kind": "nowelizacja",
                "eli": "DU/2026/9", "pr": None,
                "delta": {"del": ["art-1"], "ins": [], "set": {}}}],
           "history": {}}
    (tmp_path / "data" / "akty" / "DU-1991-350.json").write_text(json.dumps(act), encoding="utf-8")
    pr = {"term": 10, "number": "100", "title": "o zmianie ustawy", "titleFinal": None, "state": "merged",
          "initiator": "Rada Ministrów", "eli": "DU/2026/1",
          "stages": [{"date": "2025-10-01", "kind": "Start", "name": "Projekt wpłynął do Sejmu", "decision": ""}],
          "votings": [{"date": "2025-11-10", "title": "całość projektu", "yes": 240, "no": 190, "abstain": 2}]}
    (tmp_path / "data" / "pr" / "10-100.json").write_text(json.dumps(pr), encoding="utf-8")
    return mcp.Data(str(tmp_path))


def test_mcp_state_at_applies_deltas_in_order(tmp_path):
    from lewo import mcp
    d = _mcp_data(tmp_path)
    _, data = d.history("PIT")
    keys, units = mcp.state_at(data, 1)
    assert keys == ["art-0", "art-1", "art-2"]          # ins z after=None na początek
    assert units["art-2"]["x"] == "Stawka wynosi 12 %."  # set nadpisuje brzmienie
    keys2, _ = mcp.state_at(data, 2)
    assert "art-1" not in keys2                          # del usuwa jednostkę
    assert mcp.version_at(data, "2026-06-01") == 1        # brzmienie obowiązujące, nie zaplanowane


def test_mcp_tools_resolve_act_and_link_to_source(tmp_path):
    from lewo import mcp
    d = _mcp_data(tmp_path)
    for name in ("PIT", "DU/1991/350", "DU-1991-350", "podatku dochodowym od osób fizycznych"):
        assert d.act(name)["slug"] == "DU-1991-350"
    out = mcp.call(d, "tekst", {"ustawa": "PIT", "przepis": "art-2"})
    txt = out["content"][0]["text"]
    assert "Stawka wynosi 12 %." in txt and "/akt/DU-1991-350#art-2" in txt and not out.get("isError")
    # domyślnie brzmienie obowiązujące dziś, a nie najnowsza wersja zaplanowana na 2027 r.
    assert "art. 1: Ustawa reguluje opodatkowanie." in mcp.call(d, "tekst", {"ustawa": "PIT", "przepis": "art-1"})["content"][0]["text"]
    zm = mcp.call(d, "zmiany", {"ustawa": "PIT"})["content"][0]["text"]
    assert "DU/2026/1" in zm and "10-100" in zm and "/zmiana/bbbbbbbbbbbb" in zm
    roz = mcp.call(d, "roznice", {"ustawa": "PIT", "od": "1992-01-01"})["content"][0]["text"]
    assert "było: Stawka wynosi 17 %." in roz and "jest: Stawka wynosi 12 %." in roz
    pr = mcp.call(d, "projekt", {"druk": "100"})["content"][0]["text"]
    assert "Rada Ministrów" in pr and "ogłoszona w Dzienniku Ustaw" in pr and "za 240" in pr
    # szukanie: dokładna fraza, a gdy jej nie ma – rdzenie wyrazów (polska odmiana)
    assert "art. 2" in mcp.call(d, "szukaj", {"ustawa": "PIT", "fraza": "stawka wynosi"})["content"][0]["text"]
    assert "art. 1" in mcp.call(d, "szukaj", {"ustawa": "PIT", "fraza": "opodatkowanie ustawy"})["content"][0]["text"]
    assert mcp.call(d, "tekst", {"ustawa": "nieistniejąca"}).get("isError")
    assert mcp.norm_key("art-21-ust-1-pkt-148") == "art-21/ust-1/pkt-148"
    assert mcp.norm_key("#art-27/ust-1") == "art-27/ust-1"


def test_mcp_protocol_initialize_and_tools_list(tmp_path):
    from lewo import mcp
    d = _mcp_data(tmp_path)
    init = mcp.handle(d, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init["result"]["protocolVersion"] == mcp.PROTOCOL and init["result"]["serverInfo"]["name"] == "lewo"
    assert mcp.handle(d, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    tools = mcp.handle(d, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
    assert {t["name"] for t in tools} == {"ustawy", "tekst", "zmiany", "roznice", "projekt", "szukaj"}
    assert all("fn" not in t and t["inputSchema"]["type"] == "object" for t in tools)
    assert mcp.handle(d, {"jsonrpc": "2.0", "id": 3, "method": "nic"})["error"]["code"] == -32601


def test_zrzut_bundle_has_prawo_projekty_tagi_i_notatki(tmp_path):
    """Zrzut odtwarza repozytorium: gałąź prawo, projekt druk/*, tag i notatkę."""
    import subprocess
    from lewo import dump
    src = tmp_path / "src"
    src.mkdir()
    run = lambda *a, **kw: subprocess.run(["git", "-C", str(kw.pop("cwd", src)), *a], check=True, capture_output=True, text=True)
    run("init", "-q", "-b", "prawo")
    run("config", "user.email", "t@t.invalid")
    run("config", "user.name", "T")
    (src / "DU" / "1991").mkdir(parents=True)
    (src / "DU" / "1991" / "350.tex").write_text("\\art{1}\n", encoding="utf-8")
    run("add", "-A")
    run("commit", "-q", "-m", "Baza")
    run("tag", "tj/DU/1991/350")
    run("notes", "--ref=lewo", "add", "-m", '{"parser": "0.2.0", "acts": {"DU/1991/350": {"score": 0.99}}}')
    run("checkout", "-q", "-b", "druk/10/3293")
    (src / "DU" / "1991" / "350.tex").write_text("\\art{1}\n\\art{2}\n", encoding="utf-8")
    run("commit", "-qam", "Projekt")
    run("checkout", "-q", "prawo")

    meta = dump.dump(src, tmp_path / "out", base="https://lewo.test", log=lambda *a: None)
    assert meta["prawo"]["ustawy"][0]["eli"] == "DU/1991/350"
    assert meta["prawo"]["ustawy"][0]["zgodnosc"] == 0.99
    assert meta["projekty"]["galezie"] == 1 and meta["tagi"]["tj"] == 1
    assert [f["nazwa"].endswith(".bundle") for f in meta["pliki"]][0]
    assert not (tmp_path / "out" / ".repo").exists()           # repozytorium pomocnicze usunięte
    sums = (tmp_path / "out" / "SHA256SUMS").read_text(encoding="utf-8")
    assert len(sums.strip().splitlines()) == len(list((tmp_path / "out").iterdir())) - 1

    klon = tmp_path / "klon"
    subprocess.run(["git", "clone", "-q", "--branch", "prawo", str(tmp_path / "out" / meta["pliki"][0]["nazwa"]), str(klon)], check=True)
    refs = subprocess.run(["git", "-C", str(klon), "ls-remote", "origin"], check=True, capture_output=True, text=True).stdout
    assert "refs/heads/druk/10/3293" in refs and "refs/tags/tj/DU/1991/350" in refs and "refs/notes/lewo" in refs
    assert (klon / "DU" / "1991" / "350.tex").read_text(encoding="utf-8") == "\\art{1}\n"
# ---------------------------------------------------------------- strony posłów: pamięć i treść
def _vote(term, sitting, num, topic, mps):
    return {"term": term, "sitting": sitting, "num": num, "date": f"2026-11-{num:02d}T10:00:00", "topic": topic,
            "yes": 2, "no": 1, "abstain": 0, "kind": "ELECTRONIC", "majorityType": "SIMPLE_MAJORITY",
            "votes": [{"MP": mp, "firstName": f"Imię{mp}", "lastName": f"Nazwisko{mp}", "club": club, "vote": v}
                      for mp, club, v in mps]}


def test_mp_pages_rows_without_dict_per_vote():
    """Głos posła to krotka, a dane głosowania leżą raz w vmeta – przy 2 mln głosów to setki MB różnicy."""
    from lewo import site_sejm
    from lewo import render as R
    votes = {(10, 1, 1): _vote(10, 1, 1, "głosowanie nad całością projektu ustawy", [(1, "KO", "YES"), (2, "PiS", "NO")]),
             (10, 1, 2): _vote(10, 1, 2, "poprawka nr 3", [(1, "KO", "ABSTAIN"), (2, "PiS", "YES")])}
    R.STATIC_VOTES.clear()
    R.STATIC_VOTES.update(votes)
    site = R.Site("", "", "2026-12-03", "2026-12-03T00:00:00Z", "1991-11-25", "https://lewo.test", "")
    pages = {}
    site_sejm.mp_pages(site, lambda rel, text: pages.__setitem__(rel, text), votes,
                       {(10, 1, 1): [("/pr/10-3293", "druk 3293: o PIT")]}, log=lambda *a: None)
    assert set(pages) == {"posel/10/1.html", "posel/10/2.html", "poslowie.html"}
    mp1 = pages["posel/10/1.html"]
    assert "Nazwisko1" in mp1 and "głosowanie nad całością projektu ustawy" in mp1 and "poprawka nr 3" in mp1
    assert "druk 3293: o PIT" in mp1                      # projekt doklejany z pv, nie kopiowany do każdego głosu
    assert "Najważniejsze głosowania (1)" in mp1          # całość tak, poprawka nie
    assert "KO" in mp1 and "za" in mp1
    assert "Nazwisko1" in pages["poslowie.html"] and "Nazwisko2" in pages["poslowie.html"]


def test_mp_votes_packed_roundtrip():
    """Głos posła upakowany w jedną liczbę: posiedzenie, nr głosowania, głos i klub wracają bez zmian."""
    from lewo.site_sejm import _MpVotes
    per = _MpVotes()
    per.add(10, 7, "Jan", "Kowalski", 1, 1, "YES", "KO")
    per.add(10, 7, "Jan", "Kowalski", 999, 1048575, "LIST", "")
    per.add(10, 8, "Anna", "Nowak", 54, 312, "ABSENT", "Polska2050-TD")
    assert per.rows(per[(10, 7)][2]) == [(1, 1, "YES", "KO"), (999, 1048575, "LIST", "")]
    assert per.rows(per[(10, 8)][2]) == [(54, 312, "ABSENT", "Polska2050-TD")]
    assert per[(10, 8)][:2] == ["Anna", "Nowak"]
    import pytest
    with pytest.raises(ValueError):
        per.add(10, 7, "Jan", "Kowalski", 1, 1 << 20, "YES", "KO")


def test_club_mini_uses_saved_club_table_after_votes_freed():
    """Po stronach posłów listy imienne są zwalniane; rozkład klubowy zostaje zapisany w głosowaniu."""
    from lewo import sejm
    from lewo import render as R
    v = _vote(10, 2, 5, "głosowanie nad całością", [(1, "KO", "YES"), (2, "KO", "YES"), (3, "PiS", "NO")])
    R.STATIC_VOTES.clear()
    R.STATIC_VOTES.update({(10, 2, 5): v})
    full = R.club_mini(v)
    assert "KO" in full and "za" in full and "PiS" in full
    v["clubs"] = sejm.club_table(v)
    v["votes"] = None
    assert R.club_mini(v) == full                          # ten sam wynik bez list imiennych
    R.STATIC_VOTES.clear()


# ---------------------------------------------------------------- posiedzenia Sejmu i „Teraz w Sejmie”
def _site():
    from lewo import render as R
    return R.Site("", "", "2026-12-04", "2026-12-04T00:00:00Z", "1991-11-25", "https://lewo.test", "")


SITTINGS = [
    {"term": 10, "number": 71, "from": "2026-12-04", "to": "2026-12-04", "days": ["2026-12-04"], "current": True, "title": ""},
    {"term": 10, "number": 70, "from": "2026-12-01", "to": "2026-12-03", "days": [], "current": False, "title": ""},
    {"term": 10, "number": 0, "from": "2027-01-13", "to": "2027-01-15", "days": [], "current": False, "title": ""},
    {"term": 9, "number": 40, "from": "2022-05-10", "to": "2022-05-12", "days": [], "current": False, "title": ""},
]


def test_page_sittings_shows_current_and_events():
    from lewo import render_sejm as RS
    ev = {(10, 70): [
        {"kind": "etap", "key": "10-3087", "number": "3087", "date": "2026-12-03",
         "name": "III czytanie na posiedzeniu Sejmu", "decision": "uchwalono", "title": "o zmianie Kodeksu…"},
        {"kind": "glosowanie", "key": "10-3087", "number": "3087", "date": "2026-12-03", "topic": "całość projektu",
         "yes": 240, "no": 190, "abstain": 2, "num": 12, "result": "przyjęto", "key_vote": True, "title": "x"}]}
    html = RS.page_sittings(_site(), SITTINGS, ev, "2026-12-04", 10, [9, 10])
    assert "Trwa 71. posiedzenie Sejmu" in html and 'id="p10-70"' in html
    assert "III czytanie" in html and "uchwalono" in html and "240 za" in html and "przyjęto" in html
    assert "Posiedzenie (planowane)" in html                     # termin bez numeru
    assert "9. kadencja</a>" in html                             # starsze kadencje na osobnych stronach
    # bez trwającego posiedzenia pokazujemy najbliższy termin
    later = [{**s, "current": False} for s in SITTINGS]
    assert "Najbliższe" in RS.page_sittings(_site(), later, {}, "2026-12-05", 10, [9, 10])


def test_current_sitting_only_when_date_matches():
    """API oznacza jako bieżące także ostatnie posiedzenie zamkniętej kadencji – liczy się data."""
    from lewo import render_sejm as RS
    stale = {"term": 7, "number": 102, "from": "2015-10-08", "to": "2015-10-09", "current": True}
    assert not RS.is_now(stale, "2026-12-04")
    assert RS.is_now(SITTINGS[0], "2026-12-04")
    html = RS.page_sittings(_site(), [stale], {}, "2026-12-04", 7, [7, 10])
    assert "Trwa" not in html


def test_sejm_now_groups_projects_by_stage():
    from lewo import render as R
    now = [{"state": "komisja", "label": "w komisji",
            "items": [{"key": "10-2806", "number": "2806", "title": "o zmianie ustawy – Prawo przedsiębiorców",
                       "initiator": "posłowie", "since": "2026-11-19", "days": 15, "acts": ["VAT"], "state": "open",
                       "last": "I czytanie"}]},
           {"state": "ogloszona", "label": "ogłoszona, czeka na wejście w życie",
            "items": [{"key": "10-2580", "number": "2580", "title": "o osobistych kontach inwestycyjnych",
                       "initiator": "Rada Ministrów", "since": "2027-01-01", "entry": "2027-01-01", "days": None,
                       "parts": 1, "acts": ["PIT"], "state": "merged", "last": "Dz.U. 2026 poz. 1098"}]}]
    html = R.sejm_now_html(now, SITTINGS, "2026-12-04")
    assert "Trwa 71. posiedzenie Sejmu" in html and "W komisji" in html     # tory tablicy kanban
    assert "/pr/10-2806" in html and "15 dni na tym etapie" in html and "VAT" in html
    assert "wejdzie w życie 1 sty 2027" in html
    assert R.sejm_now_html([], SITTINGS, "2026-12-04") == ""      # brak projektów w toku: brak sekcji


def test_whole_law_card_and_pipeline():
    """Nagłówek pokazuje stan wszystkich ustaw, a /proces – cały proces w Sejmie."""
    from lewo import render as R
    from lewo import render_sejm as RS
    acts = [{"eli": "DU/1991/350", "slug": "pit", "title": "Ustawa z dnia 26 lipca 1991 r. o podatku dochodowym od osób fizycznych"},
            {"eli": "DU/2004/535", "slug": "vat", "title": "Ustawa z dnia 11 marca 2004 r. o podatku od towarów i usług"}]
    commits = [{"sha": "a" * 40, "date": "2026-11-05", "subject": "Dz.U. 2026 poz. 1371", "kind": "nowelizacja",
                "acts": ["DU/1991/350"], "eli": "DU/2026/1371"},
               {"sha": "b" * 40, "date": "2027-01-01", "subject": "Dz.U. 2026 poz. 1541", "kind": "nowelizacja",
                "acts": ["DU/1991/350", "DU/2004/535"], "eli": "DU/2026/1541"},
               {"sha": "c" * 40, "date": "2027-01-01", "subject": "Dz.U. 2026 poz. 1555", "kind": "nowelizacja",
                "acts": ["DU/1991/350"], "eli": "DU/2026/1555"}]
    card = R.whole_law_card(acts, commits, "2026-12-04", now=[{"state": "komisja", "label": "w komisji", "items": [1, 2]}])
    assert "Stan całego prawa" in card and "2 ustaw" in card
    assert "2 zmiany czekają na wejście w życie" in card and "2 projekty w Sejmie zmieniają te ustawy" in card
    assert "dziś – wyżej zmiany zaplanowane" in card          # linia dnia dzisiejszego rozdziela zmiany
    # wiersz to dzień: nazwa ustawy i liczba jej zmian, bez nazwy aktu zmieniającego
    assert "<b>PIT</b> <span class=\"n\">2 zmiany</span>" in card
    assert "<b>VAT</b> <span class=\"n\">1 zmiana</span>" in card
    assert "Dz.U. 2026 poz. 1541" not in card and "Dz.U. 2026 poz. 1371" not in card
    assert "/zmiana/aaaaaaaaaaaa" in card                     # jedna zmiana danego dnia: link wprost do niej
    assert "/akt/pit/historia" in card                        # kilka zmian: historia ustawy
    assert "za 28 dni" in card and "obowiązuje" not in card   # ile dni do wejścia tylko przy zmianach zaplanowanych

    # więcej terminów niż mieści nagłówek: jeden wiersz o dalszych, z najpóźniejszą datą
    many = commits + [{"sha": f"{i}" * 40, "date": f"2027-0{i}-01", "subject": "x", "kind": "nowelizacja",
                       "acts": ["DU/2004/535"], "eli": f"DU/2026/{i}"} for i in range(2, 9)]
    card2 = R.whole_law_card(acts, many, "2026-12-04")
    assert "i 3 dalsze terminy – do 1 sie 2027" in card2

    live = [{"term": 10, "number": "3089", "state": "i_czytanie", "days": 80},
            {"term": 10, "number": "2806", "state": "komisja", "days": 14},
            {"term": 10, "number": "9999", "state": "komisja", "days": 300}]
    pipe = RS.pipeline_html(10, live, {"10-2806"})
    assert "Co jest teraz w Sejmie – 10. kadencja" in pipe
    assert "3 projekty ustaw czekają" in pipe and "(tych jest 1)" in pipe
    assert "śledzone w Lewo" in pipe and "najdłużej czeka druk 9999" in pipe


def test_sitting_summary_counts_what_sejm_did():
    from lewo import render as R
    sit = {"term": 10, "number": 70, "from": "2026-12-01", "to": "2026-12-03"}
    ev = [{"kind": "etap", "number": "3087", "name": "I czytanie na posiedzeniu Sejmu", "decision": ""},
          {"kind": "etap", "number": "3245", "name": "III czytanie na posiedzeniu Sejmu", "decision": "uchwalono"},
          {"kind": "etap", "number": "3245", "name": "Sprawozdanie komisji", "decision": ""},
          {"kind": "glosowanie", "number": "3245", "topic": "całość", "yes": 1, "no": 2, "abstain": 0}]
    out = R.sitting_summary(sit, ev)
    assert "Ostatnie posiedzenie (70." in out and "2 czytania" in out and "1 ustawa uchwalona" in out
    assert "1 sprawozdanie komisji" in out and "1 głosowanie" in out and "2 projekty" in out
    assert "/posiedzenia/10#p10-70" in out
    assert R.sitting_summary(None, []) == ""


OV = {"term": 10, "today": "2026-12-04",
      "bills": [{"n": "2080", "title": "o zmianie ustawy – Kodeks wyborczy", "ini": "Senat",
                 "why": "Projekt dotyczy zniesienia zasady dwukadencyjności wójtów",
                 "lewo": False, "url": "https://www.sejm.gov.pl/Sejm10.nsf/PrzebiegProc.xsp?nr=2080",
                 "state": "senat", "since": "2026-12-03", "days": 1},
                {"n": "3293", "title": "o zmianie ustawy o podatku dochodowym od osób fizycznych", "ini": "Rada Ministrów",
                 "lewo": True, "url": "x", "state": "weto", "since": "2026-11-27", "days": 7},
                {"n": "1529", "title": "o zmianie ustawy – Kodeks wyborczy", "ini": "posłowie", "lewo": False,
                 "url": "y", "outcome": "odrzucony", "closed": "2026-10-22"}],
      "events": {"70": [{"n": "2080", "ev": [{"k": "etap", "d": "2026-12-03", "name": "III czytanie na posiedzeniu Sejmu",
                                              "dec": "uchwalono"},
                                             {"k": "glos", "d": "2026-12-03", "num": 25, "desc": "całość projektu ustawy",
                                              "y": 223, "n": 212, "a": 7},
                                             {"k": "glos", "d": "2026-12-03", "num": 24, "desc": "poprawka 1",
                                              "y": 10, "n": 20, "a": 0}]},
                        {"n": "3293", "ev": [{"k": "etap", "d": "2026-12-02", "name": "II czytanie na posiedzeniu Sejmu",
                                              "dec": ""}]}]}}


def test_overview_zbiera_wszystkie_projekty_i_oznacza_pokrycie():
    """Przegląd kadencji: każdy projekt ustawy z API, nie tylko zmieniające ustawy z Lewa."""
    from lewo import sejm, site_sejm
    proc = {"term": 10, "number": 2080, "title": "Senacki projekt ustawy o zmianie ustawy - Kodeks wyborczy",
            "processStartDate": "2025-11-28",
            "stages": [{"date": "2026-12-03", "stageType": "SejmReading", "stageName": "III czytanie na posiedzeniu Sejmu",
                        "decision": "uchwalono", "sittingNum": 70,
                        "children": [{"date": "2026-12-03", "stageType": "Voting", "stageName": "Głosowanie",
                                      "voting": {"sitting": 70, "votingNumber": 25, "yes": 223, "no": 212, "abstain": 7,
                                                 "description": "całość projektu ustawy", "date": "2026-12-03T18:49:35"}}]}]}
    tracked = {"term": 10, "number": 3293, "title": "Rządowy projekt ustawy o zmianie ustawy o podatku dochodowym",
               "processStartDate": "2026-10-01", "stages": [{"date": "2026-10-20", "stageType": "Start",
                                                             "stageName": "Projekt wpłynął do Sejmu"}]}
    old = sejm._BILLS.get(10)
    sejm._BILLS[10] = [proc, tracked]
    try:
        ov = site_sejm.overview(10, "2026-12-04", {"10-3293"}, log=lambda *a: None)
    finally:
        sejm._BILLS.pop(10, None)
        if old is not None:
            sejm._BILLS[10] = old
    by = site_sejm.overview_index(ov)
    assert set(by) == {"2080", "3293"}
    assert by["2080"]["lewo"] is False and by["3293"]["lewo"] is True
    assert by["2080"]["state"] == "senat"                      # po III czytaniu ustawa jest w Senacie
    ev = {x["n"]: x["ev"] for x in ov["events"]["70"]}         # zdarzenia pod numerem posiedzenia
    assert [e["k"] for e in ev["2080"]] == ["etap", "glos"]
    assert ev["2080"][1]["y"] == 223 and ev["2080"][0]["dec"] == "uchwalono"
    assert "3293" not in ev                                   # bez etapu na posiedzeniu


def test_posiedzenia_pokazuja_wszystkie_projekty_z_oznaczeniem_lewa():
    from lewo import render_sejm as RS
    html = RS.page_sittings(_site(), SITTINGS, {}, "2026-12-04", 10, [9, 10], ov=OV)
    assert "druk 2080" in html and "Kodeks wyborczy" in html           # projekt spoza zakresu Lewa
    assert "zniesienia zasady dwukadencyjności" in html                # czego projekt dotyczy, nie tylko tytuł druku
    assert "III czytanie na posiedzeniu Sejmu – uchwalono" in html
    assert "całość projektu ustawy: <b>223</b> za · 212 przeciw" in html
    assert "i 1 dalsze głosowanie" in html                             # poprawki zliczone, nie rozpisane
    assert "PrzebiegProc.xsp?nr=2080" in html                          # bez tekstu w Lewie: link do Sejmu
    assert "/pr/10-3293" in html and "pełny tekst w Lewie" in html     # śledzony projekt prowadzi do Lewa
    assert "<b>2</b> projekty ustaw" in html and "<b>1</b> ustawa uchwalona" in html
    assert "1 zmienia ustawy z pełnym tekstem w Lewie" in html


def test_strona_projektow_liczy_wszystkie_i_filtruje():
    from lewo import render_sejm as RS
    html = RS.page_bills(_site(), OV, "2026-12-04")
    assert "Wszystkie projekty ustaw w Sejmie – 10. kadencja" in html
    assert "<b>3</b>" in html and "<b>2</b> czekają" in html            # 3 wniesione, 2 w toku
    assert "odrzucony: <b>1</b>" in html                                # zakończone poza listą
    assert "data-f=\"lewo\"" in html and "w Lewie (1)" in html
    assert "zniesienia zasady dwukadencyjności" in html                # opis wpada też w wyszukiwarkę tabeli
    assert "PrzebiegProc.xsp?nr=2080" in html and "/pr/10-3293" in html


def test_panel_na_stronie_glownej_pokazuje_ostatnie_posiedzenie():
    from lewo import render as R
    now = [{"state": "weto", "label": "weto czeka na Sejm",
            "items": [{"key": "10-3293", "number": "3293", "title": "PIT", "initiator": "Rada Ministrów",
                       "since": "2026-11-27", "days": 7, "acts": ["PIT"], "state": "open", "last": "weto"}]}]
    html = R.sejm_now_html(now, SITTINGS, "2026-12-04", OV, None, 11)
    assert "Trwa 71. posiedzenie Sejmu" in html
    assert "Co Sejm zrobił na 70. posiedzeniu" in html
    assert "druk 2080" in html and "223:212" in html                   # wynik głosowania nad całością
    assert "zniesienia zasady dwukadencyjności" in html
    assert ">2<" in html and "projekty ustaw czekają w Sejmie" in html  # liczby z całego Sejmu
    assert html.index("druk 2080") < html.index("druk 3293")           # uchwalone na początku listy
    assert "ustaw z pełną historią tekstu w Lewie" in html
    assert "/projekty" in html and "/posiedzenia/10#p10-70" in html


def test_tablica_kanban_uklada_projekty_po_torach():
    """Strona główna: kolumna = etap procesu, karta = projekt; śledzone w Lewie na początku."""
    from lewo import render as R
    now = [{"state": "weto", "label": "weto czeka na Sejm",
            "items": [{"key": "10-3293", "number": "3293", "title": "PIT", "initiator": "Rada Ministrów",
                       "since": "2026-11-27", "days": 7, "acts": ["PIT"], "state": "open", "last": "weto"}]},
           {"state": "ogloszona", "label": "ogłoszona, czeka na wejście w życie",
            "items": [{"key": "10-2580", "number": "2580", "title": "o kontach inwestycyjnych", "initiator": "Rada Ministrów",
                       "since": "2027-01-01", "entry": "2027-01-01", "days": None, "acts": ["PIT"], "state": "merged",
                       "last": "Dz.U. 2026 poz. 1098"}]}]
    html = R.sejm_board(now, OV)
    assert 'id="etap-senat"' in html and "W Senacie" in html
    assert 'id="etap-weto"' in html and "/pr/10-3293" in html
    assert "druk 2080" in html and 'data-v="senat"' in html          # projekt spoza Lewa też ma kartę i filtr
    assert 'data-v="weto lewo"' in html and "w Lewie: 1" in html
    assert "wejdzie w życie 1 sty 2027" in html                      # tor „czeka na wejście w życie” z danych Lewa
    assert "zniesienia zasady dwukadencyjności" in html              # karta mówi, czego projekt dotyczy


def test_tablica_zmian_w_prawie_dzieli_na_czeka_i_weszlo():
    from lewo import render as R
    acts = {"DU/1991/350": {"eli": "DU/1991/350", "title": "Ustawa z dnia 26 lipca 1991 r. o podatku dochodowym od osób fizycznych"}}
    commits = [{"sha": "a" * 40, "date": "2026-12-01", "subject": "Dz.U. 2026 poz. 1347", "kind": "nowelizacja", "acts": ["DU/1991/350"]},
               {"sha": "b" * 40, "date": "2027-01-01", "subject": "Dz.U. 2026 poz. 1541", "kind": "nowelizacja", "acts": ["DU/1991/350"]},
               {"sha": "c" * 40, "date": "2026-05-05", "subject": "Dz.U. 2026 poz. 100", "kind": "nowelizacja", "acts": ["DU/1991/350"]}]
    html = R.law_board(commits, acts, "2026-12-04")
    assert 'id="zmiany-czekaja"' in html and "za 28 dni" in html
    assert 'id="zmiany-weszly"' in html and "obowiązuje" in html and "/zmiana/aaaaaaaaaaaa" in html
    assert 'id="zmiany-wczesniej"' in html and "/zmiana/cccccccccccc" in html
    assert "PIT" in html


def test_przeglad_sejmu_odswieza_sie_przyrostowo():
    """Lekki build dopytuje API tylko o procesy ze zmianą od poprzedniego builda."""
    from lewo import sejm, site_sejm
    prev = {"term": 10, "today": "2026-12-04", "acts": 11,
            "bills": [{"n": "100", "title": "stary projekt", "ini": "posłowie", "lewo": False, "url": "u",
                       "state": "komisja", "since": "2026-10-05", "days": 60, "chg": "2026-11-01T10:00:00"},
                      {"n": "200", "title": "ruszył projekt", "ini": "Senat", "lewo": False, "url": "u",
                       "state": "komisja", "since": "2026-10-01", "days": 64, "chg": "2026-11-02T10:00:00"}],
            "events": {"70": [{"n": "100", "ev": [{"k": "etap", "d": "2026-12-01", "name": "I czytanie", "dec": ""}]}]}}
    lst = [{"number": 100, "documentType": "projekt ustawy", "changeDate": "2026-11-01T10:00:00"},
           {"number": 200, "documentType": "projekt ustawy", "changeDate": "2026-12-05T09:00:00"},
           {"number": 300, "documentType": "projekt ustawy", "changeDate": "2026-12-05T09:30:00"},
           {"number": 999, "documentType": "projekt uchwały", "changeDate": "2026-12-05T09:30:00"}]
    asked = []

    def fake_process(term, number, change=""):
        asked.append(str(number))
        return {"term": term, "number": number, "title": f"Poselski projekt ustawy nr {number}",
                "processStartDate": "2026-12-01", "changeDate": change,
                "stages": [{"date": "2026-12-05", "stageType": "SejmReading", "stageName": "III czytanie na posiedzeniu Sejmu",
                            "decision": "uchwalono", "sittingNum": 71}]}
    old_list, old_proc = sejm.process_list, sejm.process
    sejm.process_list, sejm.process = (lambda term, fresh=False: lst), fake_process
    try:
        ov = site_sejm.refresh(prev, 10, "2026-12-06", {"10-300"}, log=lambda *a: None)
    finally:
        sejm.process_list, sejm.process = old_list, old_proc
    assert sorted(asked) == ["200", "300"]                 # tylko zmienione i nowe, uchwały pomijamy
    by = site_sejm.overview_index(ov)
    assert set(by) == {"100", "200", "300"}
    assert by["100"]["title"] == "stary projekt" and by["100"]["days"] == 62      # dni przeliczone na dziś
    assert by["300"]["lewo"] is True and by["200"]["state"] == "senat"            # nowy etap z API
    assert [x["n"] for x in ov["events"]["70"]] == ["100"]                        # stare zdarzenia zachowane
    assert [x["n"] for x in ov["events"]["71"]] == ["200", "300"]                 # nowe doczytane


def test_pokrycie_czyta_tytul_druku_i_trafia_w_akt_bazowy(monkeypatch):
    """Z tytułu druku wyciągamy zmieniane ustawy, a nazwę rozstrzygamy na akt bazowy w ELI."""
    from lewo import pokrycie as P

    assert P.amended_names("Poselski projekt ustawy o zmianie ustawy - Kodeks karny") == (["Kodeks karny"], False)
    assert P.amended_names("Rządowy projekt ustawy o zmianie ustawy o rynku mocy oraz niektórych innych ustaw") \
        == (["o rynku mocy"], True)                      # „niektóre inne ustawy”: tytuł ich nie wymienia
    names, _ = P.amended_names("Senacki projekt ustawy o zmianie ustawy - Kodeks karny, ustawy - Kodeks "
                               "postępowania karnego i ustawy o Policji")
    assert names == ["Kodeks karny", "Kodeks postępowania karnego", "o Policji"]
    assert P.amended_names("Poselski projekt ustawy o bezpiecznym przerywaniu ciąży") == ([], False)
    # nowelizacja nowelizacji nie jest osobnym aktem do śledzenia
    assert P.amended_names("Projekt ustawy o zmianie ustawy o zmianie ustawy o podatku akcyzowym") == ([], False)

    # „o ochronie zwierząt” nie może trafić w „o ochronie zwierząt wykorzystywanych do celów naukowych”
    # ani w nowelizację, której tytuł kończy się tak samo
    items = [{"ELI": "DU/2015/266", "type": "Ustawa", "title": "Ustawa z dnia 15 stycznia 2015 r. o ochronie "
              "zwierząt wykorzystywanych do celów naukowych"},
             {"ELI": "DU/2024/9", "type": "Ustawa", "title": "Ustawa z dnia 3 stycznia 2024 r. o zmianie ustawy "
              "o ochronie zwierząt"},
             {"ELI": "DU/2026/77", "type": "Obwieszczenie", "title": "Obwieszczenie w sprawie ogłoszenia "
              "jednolitego tekstu ustawy o ochronie zwierząt",
              "references": {"Tekst jednolity dla aktu": [{"id": "DU/1997/724"}]}}]
    meta = {"ELI": "DU/1997/724", "type": "Ustawa", "title": "Ustawa z dnia 21 sierpnia 1997 r. o ochronie zwierząt.",
            "references": {"Akty zmieniające": [{"id": "DU/2024/9", "date": "2024-01-03"},
                                                {"id": "DU/2030/1", "date": "2030-01-01"}]}}
    monkeypatch.setattr(P, "search", lambda name, limit=50: items)
    monkeypatch.setattr(P.eli, "act", lambda e, force=False: meta if e == "DU/1997/724" else {})
    got = P.resolve("o ochronie zwierząt")
    assert got["ELI"] == "DU/1997/724"
    assert P.amending_count(got, "1991-11-25", "2027-12-31") == 1      # poza horyzontem nie liczymy

    rows = P.coverage([{"n": "100", "title": "Poselski projekt ustawy o zmianie ustawy o ochronie zwierząt"},
                       {"n": "101", "title": "Poselski projekt ustawy o zmianie ustawy o ochronie zwierząt"}],
                      {"DU/1997/724"}, "1991-11-25", "2027-12-31", log=lambda m: None)
    assert rows[0]["bills"] == 2 and rows[0]["covered"] and rows[0]["prints"] == ["100", "101"]


def test_load_from_www_remaps_rebuilt_prawo(tmp_path):
    """Gdy gałąź prawo została przebudowana (nowe SHA), lekki build --reuse-www przemapowuje merge_commits."""
    import json
    from lewo.site import load_from_www
    prev = tmp_path / "www-prev"
    (prev / "data" / "pr").mkdir(parents=True)
    (prev / "data" / "index.json").write_text(json.dumps({
        "commits": [{"sha": "old111", "eli": "DU/2025/1", "date": "2025-05-01", "kind": "nowelizacja", "pr": "10-100"}],
        "prs": [{"key": "10-100", "title": "Test", "state": "merged", "date": "2025-05-01"}],
    }), encoding="utf-8")
    (prev / "data" / "pr" / "10-100.json").write_text(json.dumps({
        "term": 10, "number": "100", "title": "Test", "state": "merged",
        "merge_commits": [{"sha": "old111", "date": "2025-05-01", "subject": "Stary"}],
    }), encoding="utf-8")
    commits = [{"sha": "new222", "eli": "DU/2025/1", "date": "2025-05-01", "kind": "nowelizacja", "subject": "Nowy"}]
    _, pr_data, _ = load_from_www(prev, tmp_path, commits, log=lambda *a: None)
    assert commits[0].get("pr") == "10-100"
    assert [m["sha"] for m in pr_data["10-100"]["merge_commits"]] == ["new222"]


def test_site_sejm_prepare_streaming(monkeypatch):
    """Strumieniowe prepare() zapisuje strony głosowań i posłów, a w STATIC_VOTES zostawia sam rozkład klubowy."""
    from lewo import render as R, sejm, site_sejm
    site = R.Site("", "", "2026-12-08", "2026-12-08T00:00:00+00:00", "1991-11-25")
    sample_vote = {
        "date": "2026-12-03T12:00:00", "topic": "Głosowanie nad całością projektu", "yes": 1, "no": 0, "abstain": 0,
        "votes": [{"MP": 1, "firstName": "Jan", "lastName": "Kowalski", "club": "KlubA", "vote": "YES"}],
    }
    monkeypatch.setattr(sejm, "committees", lambda t: [])
    monkeypatch.setattr(sejm, "voting", lambda t, s, n: dict(sample_vote))
    pages: dict[str, str] = {}
    pr_data = {"10-100": {"term": 10, "number": "100", "title": "Projekt", "votings": [{"term": 10, "sitting": 70, "num": 5}]}}
    ctx = site_sejm.prepare(pr_data, log=lambda *a: None, site=site, write=lambda rel, txt: pages.__setitem__(rel, txt))
    assert ctx["votes_written"] is True and ctx["votes"] == {}
    assert "glosowanie/10/70/5.html" in pages and "posel/10/1.html" in pages and "poslowie.html" in pages
    assert (10, 70, 5) in R.STATIC_VOTES
    assert "clubs" in R.STATIC_VOTES[(10, 70, 5)] and "votes" not in R.STATIC_VOTES[(10, 70, 5)]


# ---------------------------------------------------------------- build przyrostowy (--reuse-prawo)
def _fake_prawo(tmp_path):
    """Mała gotowa gałąź `prawo`: dwa akty, baza, nowelizacja wspólna i tekst jednolity."""
    import json
    from lewo import build as B
    repo = tmp_path / "prev"
    repo.mkdir()
    g = B.Git(repo)
    g.run("init", "-q", "-b", "prawo")
    (repo / "lewo.cls").write_text(latex.LEWO_CLS, encoding="utf-8")
    (repo / "README.md").write_text(B.README, encoding="utf-8")

    def tex(eli, title, body):
        return ("% Lewo\n\\documentclass{lewo}\n\\begin{document}\n"
                f"\\akt{{{eli}}}{{{title}}}\n{body}\n\\end{{document}}\n")

    def commit(msg, date, note):
        sha = g.commit(msg, date, "Dziennik Ustaw RP")
        g.note(sha, note)
        return sha

    (repo / "DU/1964").mkdir(parents=True)
    (repo / "DU/1964/59.tex").write_text(tex("DU/1964/59", "Ustawa z dnia 1 stycznia 1964 r. o A", "\\art{1}{A}"),
                                         encoding="utf-8")
    commit("Baza: tekst ogłoszony Dz.U. 1964 poz. 59\n\nUstawa z dnia 1 stycznia 1964 r. o A\n\n"
           "ELI: DU/1964/59\nTyp: tekst-ogloszony\nAkty: DU/1964/59\n", "1965-01-01",
           {"parser": "0.2.0", "kind": "base", "eli": "DU/1964/59", "acts": {"DU/1964/59": {"units": 1}}})
    (repo / "DU/2000").mkdir(parents=True)
    (repo / "DU/2000/7.tex").write_text(tex("DU/2000/7", "Ustawa z dnia 1 stycznia 2000 r. o B", "\\art{1}{B}"),
                                        encoding="utf-8")
    commit("Baza: tekst jednolity Dz.U. 2000 poz. 7\n\nObwieszczenie\n\n"
           "ELI: DU/2000/7\nTyp: tekst-jednolity\nAkty: DU/2000/7\n", "2000-01-01",
           {"parser": "0.2.0", "kind": "base", "eli": "DU/2000/7", "acts": {"DU/2000/7": {"units": 1}}})
    (repo / "DU/1964/59.tex").write_text(tex("DU/1964/59", "Ustawa z dnia 1 stycznia 1964 r. o A", "\\art{1}{A2}"),
                                         encoding="utf-8")
    (repo / "DU/2000/7.tex").write_text(tex("DU/2000/7", "Ustawa z dnia 1 stycznia 2000 r. o B", "\\art{1}{B2}"),
                                        encoding="utf-8")
    commit("Dz.U. 2001 poz. 9: o zmianie ustaw\n\nUstawa z dnia 1 marca 2001 r. o zmianie ustaw\n\n"
           "ELI: DU/2001/9\nTyp: nowelizacja\nWchodzi-w-zycie: 2001-04-01\nOgloszono: 2001-03-01\n"
           "Akty: DU/1964/59, DU/2000/7\n", "2001-04-01",
           {"parser": "0.2.0", "kind": "amend", "eli": "DU/2001/9",
            "acts": {"DU/1964/59": {"source": "html", "ops": 1, "ok": 1},
                     "DU/2000/7": {"source": "html", "ops": 1, "ok": 1}}})
    (repo / "DU/2000/7.tex").write_text(tex("DU/2000/7", "Ustawa z dnia 1 stycznia 2000 r. o B", "\\art{1}{B3}"),
                                        encoding="utf-8")
    sha = commit("Tekst jednolity: Dz.U. 2005 poz. 11 (punkt kontrolny)\n\nObwieszczenie\n\n"
                 "ELI: DU/2005/11\nTyp: tekst-jednolity\nAkty: DU/2000/7\n", "2005-02-01",
                 {"parser": "0.2.0", "kind": "checkpoint", "eli": "DU/2005/11",
                  "acts": {"DU/2000/7": {"score": 0.98, "mismatch_units": 1, "units": 50}}})
    g.tag("tj/DU/2005/11", sha)
    assert json.loads(g.run("notes", "--ref=lewo", "show", sha))["kind"] == "checkpoint"
    return repo


def test_read_prev_czyta_zdarzenia_i_notatki(tmp_path):
    from lewo.build import Blobs, read_prev
    prev = _fake_prawo(tmp_path)
    cs = read_prev(prev, {"DU/1964/59", "DU/2000/7"}, log=lambda *a: None)
    assert [(c.date, c.kind, c.eli) for c in cs] == [
        ("1965-01-01", "base", "DU/1964/59"),      # data sprzed 1970 r. z trailera Data-zdarzenia
        ("2000-01-01", "base", "DU/2000/7"),
        ("2001-04-01", "amend", "DU/2001/9"),
        ("2005-02-01", "checkpoint", "DU/2005/11"),
    ]
    assert cs[2].acts == ["DU/1964/59", "DU/2000/7"] and cs[2].announced == "2001-03-01"
    assert cs[3].note["acts"]["DU/2000/7"]["score"] == 0.98
    # akt poza konfiguracją wypada ze zdarzeń
    only_b = read_prev(prev, {"DU/2000/7"}, log=lambda *a: None)
    assert [c.acts for c in only_b] == [["DU/2000/7"]] * 3
    b = Blobs(prev)
    assert "B3" in b.text(cs[3].sha, "DU/2000/7.tex") and "A2" in b.text(cs[3].sha, "DU/1964/59.tex")
    b.close()


def test_build_przyrostowy_odtwarza_historie_bez_parsowania(tmp_path, monkeypatch):
    """Akty, które już są w gałęzi prawo, wracają jako identyczne commity – bez API i parsera."""
    import subprocess
    from lewo import build as B
    prev = _fake_prawo(tmp_path)
    monkeypatch.setattr(B.eli, "prefetch", lambda *a, **k: 0)
    monkeypatch.setattr(B.eli, "act", lambda *a, **k: (_ for _ in ()).throw(AssertionError("brak API w buildzie przyrostowym")))
    monkeypatch.setattr("lewo.sejm.terms", lambda: [])
    out = tmp_path / "out"
    rep = B.build(["DU/1964/59", "DU/2000/7"], "2023-11-13", "2026-12-31", out,
                  log=lambda *a: None, reuse=prev)

    def chain(repo):
        raw = subprocess.check_output(["git", "-C", str(repo), "log", "--reverse", "--notes=lewo",
                                       "--format=%T%x1f%ad%x1f%B%x1f%N%x1e", "--date=short", "prawo"], text=True)
        return [c.strip("\n") for c in raw.split("\x1e") if c.strip()]

    assert chain(out) == chain(prev)                      # drzewa, daty, opisy i notatki jeden do jednego
    assert rep["acts"]["DU/2000/7"]["checkpoints"] == [
        {"tj": "DU/2005/11", "date": "2005-02-01", "mismatch": 1, "units": 50, "score": 0.98}]
    assert rep["acts"]["DU/1964/59"]["base"] == "DU/1964/59"
    assert len(rep["acts"]["DU/2000/7"]["amendments"]) == 1
    assert subprocess.check_output(["git", "-C", str(out), "tag"], text=True).split() == ["tj/DU/2005/11"]


def test_odpowiedz_zapory_nie_trafia_do_cache(tmp_path, monkeypatch):
    """Strona zapory F5 ma kod 200; bez rozpoznania trafiała do cache jako dane i psuła kolejne buildy."""
    from lewo import eli
    rejected = (b"<html><head><title>Request Rejected</title></head><body>The requested URL was rejected."
                b" Please consult with your administrator.<br><br>Your support ID is: <1>")
    assert eli.blocked(rejected, binary=False) and eli.blocked(rejected, binary=True)
    assert not eli.blocked(b'{"title": "Ustawa"}', binary=False)
    assert not eli.blocked(b"<!DOCTYPE html>\n<html><body>Tekst aktu", binary=True)   # tekst aktu w HTML
    monkeypatch.setattr(eli, "CACHE", tmp_path)
    monkeypatch.setattr(eli, "COOKIE", "")
    monkeypatch.setattr(eli.time, "sleep", lambda *a: None)

    class Resp:
        def read(self):
            return rejected

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(eli.urllib.request, "urlopen", lambda *a, **k: Resp())
    try:
        eli.get("/eli/acts/DU/2000/1", retries=2)
        raise AssertionError("powinno rzucić wyjątkiem")
    except RuntimeError as e:
        assert "LEWO_COOKIE" in str(e)
    assert not (tmp_path / "eli__acts__DU__2000__1").exists()


def test_odstep_tylko_na_adresach_pilnowanych_przez_zapore(monkeypatch):
    """Mitygacja zapory objęła adresy odpytywane najgęściej: do nich chodzimy z odstępem."""
    from lewo import eli
    for p in ("/sejm/term", "/sejm/term10", "/sejm/term10/processes?limit=500&offset=0",
              "/sejm/term10/proceedings", "/eli/acts", "/eli/acts/DU", "/eli/acts/DU/2026",
              "/eli/acts/search?publisher=DU&year=2026"):
        assert eli.RX_HOT.match(p), p
    for p in ("/eli/acts/DU/2026/203", "/eli/acts/DU/2026/203/text.pdf", "/sejm/term10/MP/1"):
        assert not eli.RX_HOT.match(p), p

    czekano = []
    monkeypatch.setattr(eli, "HOT_GAP", 1.0)
    monkeypatch.setattr(eli, "_HOT_LAST", [0.0])
    monkeypatch.setattr(eli.time, "sleep", lambda s: czekano.append(s))
    monkeypatch.setattr(eli.time, "monotonic", lambda: 100.0)
    eli._hot_wait("/eli/acts/DU/2026/203")          # pojedynczy akt – bez odstępu
    assert czekano == []
    eli._hot_wait("/sejm/term10/processes?limit=500&offset=0")
    eli._hot_wait("/eli/acts/DU")                   # zaraz po poprzednim – pełny odstęp
    assert czekano and abs(czekano[-1] - 1.0) < 0.01


def test_blokada_zapory_nie_kasuje_buildu_gdy_dane_sa_w_cache(tmp_path, monkeypatch):
    """Zapora blokuje odświeżenie, ale wpis z cache jest poprawny: build kończy się na nieświeżych danych."""
    from lewo import eli
    rejected = b"<html><head><title>Request Rejected</title></head><body>The requested URL was rejected."
    monkeypatch.setattr(eli, "CACHE", tmp_path)
    monkeypatch.setattr(eli, "STALE", set())
    monkeypatch.setattr(eli.time, "sleep", lambda *a: None)
    (tmp_path / "sejm__term10__processes").write_bytes(b'[{"number": "1"}]')

    prob = []

    class Resp:
        def read(self):
            prob.append(1)
            return rejected

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(eli.urllib.request, "urlopen", lambda *a, **k: Resp())
    assert eli.get("/sejm/term10/processes", force=True, retries=2) == [{"number": "1"}]
    assert len(prob) == 2                       # próby sieciowe, potem cofnięcie się do cache
    assert "/sejm/term10/processes" in eli.STALE
    # druga prośba o te same dane już nie dobija się do zapory
    assert eli.get("/sejm/term10/processes", force=True, retries=2) == [{"number": "1"}]
    assert len(prob) == 2
    # dane, których nigdy nie pobrano, dalej są błędem – nie udajemy, że build się udał
    try:
        eli.get("/sejm/term10/processes/7", force=True, retries=2)
        raise AssertionError("powinno rzucić wyjątkiem")
    except RuntimeError:
        pass


def test_cache_tekstu_pdf_omija_powtorna_ekstrakcje(tmp_path, monkeypatch):
    """Ten sam PDF czytany dwa razy: drugi raz z dysku, bez pdfplumbera (najdroższy krok builda)."""
    from lewo import textify
    monkeypatch.setenv("LEWO_CACHE", str(tmp_path))
    calls = []

    def fake(pdf, min_size=9.5):
        calls.append((pdf, min_size))
        return ["Art. 1. Treść", "2. Druga linia"]

    monkeypatch.setattr(textify, "_pdf_to_lines", fake)
    assert textify.pdf_to_lines(b"%PDF-1.7 aaa") == ["Art. 1. Treść", "2. Druga linia"]
    assert textify.pdf_to_lines(b"%PDF-1.7 aaa") == ["Art. 1. Treść", "2. Druga linia"]
    assert len(calls) == 1
    assert len(list((tmp_path / "pdftext").glob("*.json"))) == 1
    # inny plik i inny próg czcionki to inny klucz
    textify.pdf_to_lines(b"%PDF-1.7 bbb")
    textify.pdf_to_lines(b"%PDF-1.7 aaa", min_size=7.0)
    assert len(calls) == 3


def test_cache_tekstu_pdf_znosi_uszkodzony_plik(tmp_path, monkeypatch):
    """Uszkodzony albo niezapisywalny cache nie może zatrzymać builda – liczy się tylko wynik."""
    from lewo import textify
    monkeypatch.setenv("LEWO_CACHE", str(tmp_path))
    monkeypatch.setattr(textify, "_pdf_to_lines", lambda pdf, min_size=9.5: ["Art. 1."])
    assert textify.pdf_to_lines(b"%PDF x") == ["Art. 1."]
    f = next((tmp_path / "pdftext").glob("*.json"))
    f.write_text("{to nie jest lista}", encoding="utf-8")
    assert textify.pdf_to_lines(b"%PDF x") == ["Art. 1."]
    monkeypatch.setenv("LEWO_CACHE", "/nie/ma/takiego/katalogu")
    assert textify.pdf_to_lines(b"%PDF y") == ["Art. 1."]


def test_podsumowanie_faz_liczy_udzial_w_czasie_builda():
    """Licznik faz: udziały z rzeczywistego czasu builda, reszta jawnie, podfazy osobno."""
    from lewo import build as B
    B.PHASES.clear()
    B.PHASES.update({"pobieranie": 60.0, "parsowanie nowelizacji": 120.0, "  parser zmian": 90.0})
    s = B.phases_summary(300.0)
    assert s.startswith("czas: 5.0 min")
    assert "parsowanie nowelizacji 2.0 min (40%)" in s
    assert "pobieranie 1.0 min (20%)" in s
    assert "reszta 2.0 min (40%)" in s          # 300 s - 180 s w licznikach
    assert "w tym z parsowania: parser zmian 1.5 min" in s
    B.PHASES.clear()
    assert "reszta 1.0 min (100%)" in B.phases_summary(60.0)


def _ch(text, x0, size=10.0, top=100.0):
    w = 2.0 if size < 9.5 else 5.0
    return {"text": text, "x0": x0, "x1": x0 + w, "top": top, "size": size, "object_type": "char"}


def _row(*parts, top=100.0):
    """Linia PDF z kawałków (tekst, rozmiar) składanych od lewej, bez odstępów."""
    out, x = [], 50.0
    for text, size in parts:
        for t in text:
            c = _ch(t, x, size, top if size >= 9.5 else top - 0.7)
            out.append(c)
            x = c["x1"]
    return out


def test_pdf_indeks_gorny_w_nawiasie_przezywa_filtr_przypisow():
    """„Art. 9[1].” – indeks złożony drobną czcionką zostaje, odnośnik przypisu „2)” wypada."""
    from lewo import textify
    chars = _row(("Art. 9", 10.0), ("[1]", 6.5), (".", 10.0), ("2)", 6.5), (" Treść", 10.0))
    keep = textify._keep_indices(chars, 9.5)
    assert "".join(c["text"] for c in chars if c["size"] >= 9.5 or id(c) in keep) == "Art. 9[1]. Treść"


def test_pdf_gola_liczba_za_cyfra_to_indeks_ale_nie_odnosnik():
    """Starsze PDF-y: gołe „1” doklejone do numeru dostaje nawiasy; „1)” za słowem to przypis."""
    from lewo import textify
    chars = _row(("art. 387", 10.0), ("1", 6.5), (" § 2", 10.0), (" cywilnego", 10.0), ("1)", 6.5))
    keep = textify._keep_indices(chars, 9.5)
    assert "".join(c["text"] for c in chars if c["size"] >= 9.5 or id(c) in keep) == "art. 387[1] § 2 cywilnego"


def test_pdf_indeks_z_drobna_spacja_i_kolejnosc_strumienia():
    """Drobna spacja za „[27]” należy do grupy, a znaki w strumieniu mogą iść nie po kolei."""
    from lewo import textify
    chars = _row(("479", 10.0), ("[27] ", 6.5), ("– uchylony", 10.0))
    chars.reverse()
    keep = textify._keep_indices(chars, 9.5)
    kept = sorted((c for c in chars if c["size"] >= 9.5 or id(c) in keep), key=lambda c: c["x0"])
    assert "".join(c["text"] for c in kept) == "479[27] – uchylony"


def test_naglowki_kodeksow_z_liczebnikiem_slownym():
    """KSIĘGA PIERWSZA, TYTUŁ WSTĘPNY, CZĘŚĆ DRUGA to nagłówki, nie treść poprzedniego artykułu."""
    from lewo import tree, textify
    lines = ["Art. 1. Treść.", "TYTUŁ WSTĘPNY Przepisy ogólne", "Art. 2. (uchylony)",
             "CZĘŚĆ PIERWSZA POSTĘPOWANIE ROZPOZNAWCZE", "KSIĘGA pierwsza | Proces", "Art. 2[1]. § 1. Nowy."]
    units = tree.parse_units(lines)
    assert [u.seg.num for u in units] == ["1", "2", "2[1]"]
    assert units[0].text == "Treść."
    assert units[2].heading == ["CZĘŚĆ PIERWSZA | POSTĘPOWANIE ROZPOZNAWCZE", "KSIĘGA pierwsza | Proces"]
    for t in ("KSIĘGA DRUGA POSTĘPOWANIE NIEPROCESOWE", "TYTUŁ IV Strony", "Art. 505[1]. § 1. W", "§ 2[1]. Tekst"):
        assert textify.RX_MARKER.match(t), t
    # „pierwszy” w zwykłym zdaniu nie jest liczebnikiem nagłówka
    assert not tree.RX_HEAD.match("Rozdział pierwszeństwa nie ma")


def test_html_indeks_gorny_bez_spacji_przed_nawiasem():
    """<h3>Art. 112<sup>1</sup>.</h3> czytane przez get_text(" ") daje „Art. 112 [1].” – numer bez spacji."""
    from lewo import textify
    assert textify.clean("Art. 112 [1] .") == "Art. 112[1]."
    assert textify.clean("o którym mowa w art. 505 [1] § 2") == "o którym mowa w art. 505[1] § 2"
    assert textify.clean("w latach 2020 [r.]") == "w latach 2020 [r.]"


def test_act_outline_nests_headings_and_ranges():
    """Systematyka z nagłówków przy artykułach: część > dział > rozdział, zakresy artykułów."""
    from lewo.render import act_outline
    flat = [("art-1", {"t": "art", "n": "1", "h": ["CZĘŚĆ OGÓLNA", "Rozdział I | Zasady"]}),
            ("art-1/par-1", {"t": "par", "n": "1"}),
            ("art-2", {"t": "art", "n": "2"}),
            ("art-3", {"t": "art", "n": "3", "h": ["Rozdział II | Formy"]}),
            ("art-3[1]", {"t": "art", "n": "3[1]"}),
            ("art-4", {"t": "art", "n": "4", "h": ["CZĘŚĆ SZCZEGÓLNA"]})]
    out = act_outline(flat)
    assert [(n["k"], n["n"], n["a"], n["z"]) for n in out] == [("CZĘŚĆ", "OGÓLNA", "1", "3[1]"), ("CZĘŚĆ", "SZCZEGÓLNA", "4", "4")]
    assert [(c["n"], c["t"], c["a"], c["z"]) for c in out[0]["c"]] == [("I", "Zasady", "1", "2"), ("II", "Formy", "3", "3[1]")]


def test_act_label():
    from lewo.render import act_label
    assert act_label("Ustawa z dnia 26 lipca 1991 r. o podatku dochodowym od osób fizycznych") == \
        ("PIT", "o podatku dochodowym od osób fizycznych")
    assert act_label("Ustawa z dnia 21 maja 1999 r. o broni i amunicji") == ("o broni i amunicji", "")
    assert act_label("Ustawa z dnia 6 czerwca 1997 r. - Kodeks postępowania karnego") == ("Kodeks postępowania karnego", "")


def test_law_tree_groups_by_journal_and_year():
    from lewo.render import law_tree
    acts = [{"eli": "DU/1991/350", "slug": "DU-1991-350", "title": "Ustawa z dnia 26 lipca 1991 r. o podatku dochodowym od osób fizycznych",
             "versions": 3, "last": "2026-12-01", "future": 1, "units": 10,
             "checkpoints": [{"date": "2025-01-10", "eli": "DU/2025/163", "score": 0.987, "mismatch": 4, "units": 300}]},
            {"eli": "DU/1997/553", "slug": "DU-1997-553", "title": "Ustawa z dnia 6 czerwca 1997 r. - Kodeks karny",
             "versions": 2, "last": "2026-11-21", "future": 0, "units": 5, "checkpoints": []}]
    outlines = {"DU/1991/350": [{"k": "Rozdział", "n": "1", "t": "Przepisy ogólne", "a": "1", "z": "5", "r": 4, "c": [], "u": "art"}]}
    now = [{"state": "sejm", "items": [{"number": "1", "acts": ["DU/1997/553"]}]}]
    html = law_tree(acts, outlines, now, "2026-12-14")
    assert html.count('class="t-dir"') == 3                    # DU, 1991, 1997
    assert "350.tex" in html and "553.tex" in html
    assert 'href="/akt/DU-1991-350#art-1"' in html and "art. 1–5" in html
    assert "+1 czeka" in html and "1 w Sejmie" in html
    assert "Ustawa bez podziału na rozdziały" in html          # KK bez systematyki w tym przykładzie
    assert 'class="tq q-mid"' in html and "98,7%" in html and "różni się 4 z 300" in html
    assert 'class="tq q-na"' in html                          # bez tekstu jednolitego: kreska, nie 0%
    assert 'href="/jakosc#DU-1991-350"' in html


def test_strona_prawo_laczy_caly_zbior_z_ustawami_z_historia():
    from lewo import render as R
    acts = [{"eli": "DU/1991/80", "slug": "pit", "title": "Ustawa z dnia 26 lipca 1991 r. o podatku dochodowym od osób fizycznych",
             "versions": 480, "first": "1992-01-01", "last": "2026-12-01", "future": 0, "units": 10, "checkpoints": []}]
    spis = R.page_prawo(_site(), acts)
    assert 'href="/prawo" aria-current="page">Prawo</a>' in spis                 # jedna pozycja w menu zamiast Ustaw i Obowiązujących
    assert 'href="/ustawy"' not in spis and 'href="/obowiazujace"' not in spis
    assert 'data-src="https://raw.githubusercontent.com/yasiupl/lewo/obecne"' in spis
    assert "/assets/prawo.js" in spis and 'id="oblist"' in spis and 'id="obtree"' in spis
    assert 'id="obstan"' in spis and 'value="uchylone"' in spis and 'value="wszystkie"' in spis
    assert 'id="ob-hist"' in spis and 'id="drzewo"' in spis and "80.tex" in spis    # drzewo ustaw z pełną historią
    assert "data-tree-find" not in spis                                            # jedno pole wyszukiwania na stronie
    assert '{"DU/1991/80": {"s": "pit", "v": 480, "od": "1992-01-01"}}' in spis  # plakietka i odsyłacz do pełnej historii
    assert "git clone -b obecne --single-branch" in spis
    akt = R.page_prawo_akt(_site(), acts)
    assert 'id="obup"' in akt and 'id="oba"' in akt and 'id="law"' in akt and 'id="q"' in akt and 'id="obtabs"' in akt
    assert "</script>" not in R._obecne_hist([{"eli": "</script>", "slug": "x"}])
    head = R.act_head({**acts[0], "eli": "DU/1991/80"}, "tekst")
    assert 'href="/prawo/DU/1991/80">Akty wykonawcze i wyroki</a>' in head and '<a href="/prawo">Prawo</a>' in head


def test_vercel_przekierowuje_ustawy_na_prawo():
    import json, pathlib
    cfg = json.loads((pathlib.Path(__file__).resolve().parent.parent / "www" / "vercel.json").read_text(encoding="utf-8"))
    assert {"source": "/ustawy", "destination": "/prawo", "permanent": True} in cfg["redirects"]
    assert any(r["destination"] == "/prawo/akt" and r["source"].startswith("/prawo/") for r in cfg["rewrites"])


def test_cloudflare_dostaje_te_same_reguly_co_vercel():
    import json, pathlib
    from lewo.site import cloudflare_config
    cfg = json.loads((pathlib.Path(__file__).resolve().parent.parent / "www" / "vercel.json").read_text(encoding="utf-8"))
    headers, redirects = cloudflare_config(cfg)
    assert "/assets/*\n  Cache-Control: public, max-age=31536000, immutable" in headers
    assert "/*feed.xml\n" in headers and "/sw.js\n" in headers
    assert "/ustawy /prawo 301" in redirects.splitlines()
    assert "/prawo/:wyd/:rok/:poz /prawo/akt 200" in redirects.splitlines()
    assert "(" not in headers + redirects


def test_prawo_ma_marginesy_jak_inne_podstrony():
    from lewo import render as R
    import inspect
    assert "wide=True" not in inspect.getsource(R.page_prawo)
