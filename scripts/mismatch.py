"""Porównanie rekonstrukcji (commit przed tagiem t.j.) z tekstem urzędowym (tag t.j.)."""
import collections, subprocess, sys, pathlib, difflib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from lewo import latex
from lewo.versions import _index
repo, tag, path = sys.argv[1], sys.argv[2], sys.argv[3]
show = lambda rev: subprocess.check_output(["git", "-C", repo, "show", f"{rev}:{path}"]).decode()
a, _ = latex.parse(show(f"{tag}^")); b, _ = latex.parse(show(tag))
A, B = _index(a), _index(b)
cats = collections.defaultdict(list)
for k in sorted(set(A) | set(B)):
    if A.get(k) == B.get(k): continue
    if k not in A: cats["brak u nas"].append(k)
    elif k not in B: cats["nadmiar u nas"].append(k)
    else: cats["inny tekst"].append(k)
for c, ks in cats.items():
    print(f"== {c}: {len(ks)}")
    tops = collections.Counter(k.split("/")[1] for k in ks)
    print("   wg artykułu:", tops.most_common(12))
n = int(sys.argv[4]) if len(sys.argv) > 4 else 12
for k in cats["inny tekst"][:n]:
    x, y = A[k], B[k]
    sm = difflib.SequenceMatcher(None, x, y)
    ops = [(t, x[i1:i2], y[j1:j2]) for t, i1, i2, j1, j2 in sm.get_opcodes() if t != "equal"]
    print(k, ops[:4])
