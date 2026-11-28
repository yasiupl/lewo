"""python -m lewo {build,site,all} --config config/akty.yaml"""
import argparse
import datetime as dt
import pathlib
import sys

import yaml

from .build import TZ, build
from .site import build_site


def main(argv=None):
    ap = argparse.ArgumentParser(prog="lewo", description="Lewo – git dla prawa")
    ap.add_argument("cmd", choices=["build", "site", "all"])
    ap.add_argument("--config", default="config/akty.yaml")
    ap.add_argument("--repo", default="build/prawo")
    ap.add_argument("--www", default="build/www")
    ap.add_argument("--report", default="build/report.json")
    ap.add_argument("--acts", nargs="*", help="nadpisuje listę aktów z konfiguracji")
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config, encoding="utf-8"))
    if a.acts:
        cfg["akty"] = [{"eli": x} for x in a.acts]
    acts = [x["eli"] for x in cfg["akty"]]
    until = str(cfg.get("until") or dt.datetime.now(TZ).date().isoformat())
    if a.cmd in ("build", "all"):
        build(acts, str(cfg["start"]), until, pathlib.Path(a.repo), pathlib.Path(a.report))
    if a.cmd in ("site", "all"):
        build_site(pathlib.Path(a.repo), pathlib.Path(a.www), cfg)


if __name__ == "__main__":
    sys.exit(main())
