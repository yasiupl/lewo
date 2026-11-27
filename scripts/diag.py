"""Diagnostyka builda: konflikty i nierozpoznane przepisy z git notes (gałąź prawo)."""
import collections, json, re, subprocess, sys
repo = sys.argv[1] if len(sys.argv) > 1 else "build/prawo"
def git(*a): return subprocess.check_output(["git", "-C", repo, *a]).decode()
shas = git("rev-list", "--reverse", "HEAD").split()
cnt = collections.Counter(); ex = collections.defaultdict(list)
for sha in shas:
    try: n = json.loads(git("notes", "--ref=lewo", "show", sha))
    except subprocess.CalledProcessError: continue
    for act, a in n.get("acts", {}).items():
        for r in a.get("results", []):
            if r["status"] != "ok":
                k = r["status"] + ": " + re.sub(r"„[^”]*”|\d+[a-z]*", "#", r["message"])[:70]
                cnt[k] += 1; ex[k].append(f'{n["eli"]} {r["ref"]} {r["target"]} :: {r["message"][:150]}')
        for u in a.get("unparsed", []):
            k = "unparsed: " + u["reason"][:50]; cnt["unparsed"] += 1; ex["unparsed"].append(f'{n["eli"]} {u["ref"]} :: {u["text"][:160]}')
        if a.get("warning"): cnt["no-ops"] += 1; ex["no-ops"].append(n["eli"])
for k, v in cnt.most_common():
    print(f"{v:4}  {k}")
    for e in ex[k][:4]: print("        ", e)
