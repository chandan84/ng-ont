"""Gold-set gate: block releases when extraction gets worse.

Gold case format (tests/gold/*.json):
  {"source": "files/SOP-PA-003_v3.pdf", "facts": [{"class": "step", "text": "..."}]}
"""
import argparse
import json
import pathlib
import sys


def norm(s: str) -> str:
    return " ".join(s.lower().split())


def prf(expected: set, got: set) -> tuple[float, float, float]:
    tp = len(expected & got)
    p = tp / max(len(got), 1)
    r = tp / max(len(expected), 1)
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def score(gold_dir: str) -> tuple[float, float]:
    from ngont import extract, parse

    exp_all, got_all = set(), set()
    for case in sorted(pathlib.Path(gold_dir).glob("*.json")):
        gold = json.loads(case.read_text())
        exp_all |= {(case.stem, f["class"], norm(f["text"])) for f in gold["facts"]}
        facts = extract.facts(parse.to_sections(gold["source"]), case.stem, "gold")
        got_all |= {(case.stem, f["class"], norm(f["text"])) for f in facts}
    p, r, _ = prf(exp_all, got_all)
    return p, r


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", required=True)
    ap.add_argument("--min-precision", type=float, default=0.90)
    args = ap.parse_args()
    p, r = score(args.gold)
    print(f"precision={p:.3f} recall={r:.3f}")
    sys.exit(0 if p >= args.min_precision else 1)
