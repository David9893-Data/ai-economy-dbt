"""Scores the assistant on a question set, with and without the semantic view.

python assistant/evaluate.py                                   # default questions, both modes
python assistant/evaluate.py --questions questions_david --label v1
python assistant/evaluate.py --modes semantic
"""
import argparse
import csv
import warnings
from decimal import Decimal

import yaml

import core

warnings.filterwarnings("ignore", category=FutureWarning)


def _same(a, b):
    num = (int, float, Decimal)
    if isinstance(a, num) and isinstance(b, num):
        return abs(float(a) - float(b)) <= max(0.0006, abs(float(a)) * 1e-6)
    return str(a).strip().lower() == str(b).strip().lower()


def rows_match(expected, got, extra_rows=False):
    """Each expected row is found in a distinct row. Extra columns are fine, extra rows only if allowed."""
    left = list(got)
    if len(expected) > len(left) or (len(expected) < len(left) and not extra_rows):
        return False
    for row in expected:
        hit = next((g for g in left if all(any(_same(v, x) for x in g) for v in row)), None)
        if hit is None:
            return False
        left.remove(hit)
    return True


def score(q, res, run):
    if q["type"] == "refuse":
        return res["refused"]
    if res["refused"] or res["error"]:
        return False
    return any(
        rows_match(run(sql.format(mart=core.MART))[1], res["rows"], q.get("extra_rows", False))
        for sql in (q["sql"], q.get("also"))
        if sql
    )


def main(modes, name, label):
    questions = yaml.safe_load((core.ROOT / "evals" / f"{name}.yml").read_text())
    conn = core.connect()
    run = core.make_runner(conn)
    log, summary = [], []
    for mode in modes:
        ctx = core.build_context(run, mode)
        ok = {"answer": [], "refuse": []}
        for q in questions:
            res = core.answer(q["question"], run, mode, ctx)
            good = score(q, res, run)
            ok[q["type"]].append(good)
            print(f"[{mode}] {q['id']} {'OK ' if good else 'KO '} {q['question']}")
            log.append([core.MODEL, mode, q["id"], q["type"], good, res["refused"], res["error"], (res.get("gate") or {}).get("category"), res["sql"], q["question"]])
        summary.append((mode, ok))
    conn.close()
    path = core.ROOT / "evals" / f"results_{name}_{label}.csv"
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["model", "mode", "id", "type", "correct", "refused", "error", "gate", "sql", "question"])
        w.writerows(log)
    print(f"\nModèle : {core.MODEL}")
    for mode, ok in summary:
        a, r = ok["answer"], ok["refuse"]
        total = sum(a) + sum(r)
        print(f"{mode:9} total {total}/{len(a) + len(r)} | réponses {sum(a)}/{len(a)} | pièges {sum(r)}/{len(r)}")
    print(f"Détail : {path}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--modes", nargs="+", default=["raw", "semantic"], choices=["raw", "semantic"])
    p.add_argument("--questions", default="questions_sector_risk")
    p.add_argument("--label", default="latest")
    a = p.parse_args()
    main(a.modes, a.questions, a.label)
