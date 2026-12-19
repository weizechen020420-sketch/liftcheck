"""Rebuild a case-mix bridge for support performance, workload and cost."""
import argparse
import csv
from dataclasses import astuple
import json
from math import fsum, isclose
from pathlib import Path
import sqlite3
import sys

from liftcheck import MIN_PER_ARM, SRM_ALPHA, group_users, read_csv, srm_pvalue

ROOT = Path(__file__).resolve().parent
SQL = ROOT / "mix.sql"
EXAMPLES = {"early": "Early closure", "knowledge": "Knowledge redesign", "skew": "Uneven assignment"}
LABELS = {"使用咨询": "How-to questions", "支付异常": "Payment issues", "退换货": "Returns and exchanges"}


def tidy(row):
    return {k: (round(v, 6) or 0.0) if type(v) is float else v for k, v in row.items()}


def analyze(records):
    records = list(records)
    arms, groups = group_users(records)
    a, b = len(arms["A"]), len(arms["B"])
    conn = sqlite3.connect(":memory:")
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("""CREATE TABLE exposures(
            user_id TEXT PRIMARY KEY, arm TEXT, segment TEXT, closed INTEGER,
            reopened INTEGER, cost_fen INTEGER, hours_observed INTEGER)""")
        conn.executemany("INSERT INTO exposures VALUES(?,?,?,?,?,?,?)", map(astuple, records))
        cells = [dict(row) for row in conn.execute(SQL.read_text(encoding="utf-8"))]
    finally:
        conn.close()
    if (len(groups) != len(cells) or sum(r['a_n'] for r in cells) != a or
            sum(r['b_n'] for r in cells) != b):
        raise ValueError("SQL cells do not reconcile with assigned users")
    flags = []
    if min(a, b) < MIN_PER_ARM:
        flags.append("small_arm")
    if srm_pvalue(a, b) < SRM_ALPHA:
        flags.append("allocation")
    if any(not r["a_n"] or not r["b_n"] for r in cells):
        flags.append("missing_arm_in_segment")
    # Diagnostic for offsetting imbalances that disappear at the aggregate level.
    # Bonferroni applies to the family of segment checks only.
    flagged = False
    for i, r in enumerate(cells, 1):
        r["label"] = LABELS.get(r["segment"], f"Segment {i}")
        r["split_warning"] = (min(r["a_n"], r["b_n"]) > 0 and r["a_n"]+r["b_n"] >= 10
                              and srm_pvalue(r["a_n"], r["b_n"]) < SRM_ALPHA / len(cells))
        if r["split_warning"]:
            flagged = True
    if flagged:
        flags.append("segment_allocation")
    overall = {}
    for key, field, scale in (("resolved", "durable", 1000), ("reopened", "reopens", 1000),
                              ("cny", "fen", 10)):
        na = sum(r["a_"+field] or 0 for r in cells)
        nb = sum(r["b_"+field] or 0 for r in cells)
        overall["raw_"+key] = scale * (nb/b - na/a)
    bridge = None
    driver = None
    if not flags:
        bridge = {k: fsum(r[k] for r in cells) for k in
                  ("within_resolved", "mix_resolved", "within_reopened", "within_cny")}
        if not isclose(bridge["within_resolved"] + bridge["mix_resolved"],
                       overall["raw_resolved"], abs_tol=1e-9, rel_tol=0):
            raise ValueError("Unexplained difference in resolved cases")
        driver = max(cells, key=lambda r: abs(r["within_resolved"]))["label"]
        if (round(bridge["within_resolved"], 6) * round(overall["raw_resolved"], 6)) < 0:
            flags.append("direction_reversal")
    if bridge is None:
        for row in cells:
            for field in ("within_resolved", "mix_resolved", "within_reopened", "within_cny"):
                row[field] = None
    return dict(a=a, b=b, flags=flags, **tidy(overall), bridge=tidy(bridge) if bridge else None,
                largest_contributor=driver, segments=[tidy(r) for r in cells])


def build(source=None):
    files = {"input": source} if source else {k: ROOT / (k+".csv") for k in EXAMPLES}
    return {name: analyze(read_csv(path)) for name, path in files.items()}


def recommendation(row):
    if row["bridge"] is None:
        return "Pause interpretation. Check enrollment, missing records and segment coverage."
    if "direction_reversal" in row["flags"]:
        return "Pause interpretation. The direction reverses at common weights. Check the target audience."
    w = row["bridge"]
    if w["within_reopened"] > 0:
        return "Review reopened cases before counting closures as gains."
    if w["within_resolved"] <= 0:
        return "Investigate the largest segment contribution before expanding."
    if w["within_cny"] > 0:
        return "Review the extra cost against the increase in durable resolutions."
    return "Review the improvement against interval estimates and unresolved engineering issues."


def render(data):
    demo = "input" not in data
    lines = ["# Support operations review", "",
             ("Three synthetic experiments reuse the same users. Read each row separately."
              if demo else "One imported experiment. Segment labels are mapped in mix.json."),
             "Changes are B minus A per 1,000 assigned users. A resolution is a first closure with no recorded reopen in the 48-hour window.",
             "", "## What changed at the same case mix?", "",
             "| Experiment | A / B | Raw resolutions | Within segments | Mix shift | Reopens at fixed mix | CNY at fixed mix |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, row in data.items():
        w = row["bridge"]
        vals = [f"{w[k]:+.2f}" if w else "held" for k in
                ("within_resolved", "mix_resolved", "within_reopened", "within_cny")]
        lines.append(f"| {EXAMPLES.get(name, 'Input')} | {row['a']:,} / {row['b']:,} | "
                     f"{row['raw_resolved']:+.2f} | " + " | ".join(vals) + " |")
    candidate = data.get("knowledge", {}).get("bridge")
    if (demo and candidate and not data["knowledge"]["flags"]
            and candidate["within_resolved"] > 0 and candidate["within_reopened"] < 0
            and candidate["within_cny"] < 0):
        lines += ["", "Prioritize the knowledge redesign for engineering review. "
                  "It raises durable resolutions while reducing both reopens and cost at a common mix. "
                  "Keep the release on hold pending the [separate review](https://weizechen020420-sketch.github.io/liftcheck/release.html)."]
    lines += ["", "## Next decisions", ""]
    for name, row in data.items():
        lines.append(f"### {EXAMPLES.get(name, 'Input')}")
        lines += ["", recommendation(row), ""]
        if row["flags"]:
            lines += ["Review these flags — " + ", ".join(f"`{f}`" for f in row["flags"]) + ".", ""]
        if not row["bridge"]:
            lines += ["The raw difference is descriptive. Check the planned 50/50 split before using it.", ""]
        else:
            lines += [f"The **{row['largest_contributor']}** segment accounts for the largest absolute change "
                      "in durable resolutions at common weights.", ""]
        lines += ["| Segment | A / B | B share of segment | Split warning | Resolution contribution per 1,000 |",
                  "| --- | ---: | ---: | --- | ---: |"]
        for s in row['segments']:
            effect = f"{s['within_resolved']:+.2f}" if row["bridge"] else "held"
            split = "missing arm" if not s["a_n"] or not s["b_n"] else ("yes" if s["split_warning"] else "—")
            lines.append(f"| {s['label']} | {s['a_n']:,} / {s['b_n']:,} | "
                         f"{s['b_n']/(s['a_n']+s['b_n']):.1%} | {split} | {effect} |")
        lines.append("")
    lines += ["## Reading the bridge", "",
              "The reference population uses the average of the two arms’ segment shares. "
              "Within each segment we multiply the resolution-rate difference by that common share. "
              "For the mix shift we multiply the change in share by the average resolution rate. "
              "The two sums reconcile to the raw difference before rounding.", "",
              "Every denominator includes users whose first contact remained open. "
              "Reopens and cost use the same common shares. Positive cost means higher spend in B. "
              "These are descriptive estimates. Check uncertainty and operational risks before a release.",
              "", "The input has observation duration but no enrollment date. A daily trend cannot be recovered. "
              "See `mix.sql` in the source repository and [cell totals](mix.json) for the calculation.", ""]
    return "\n".join(lines)


def outputs(data):
    return {"mix.json": (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode(),
            "BRIEF.md": render(data).encode()}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, help="one CSV using LiftCheck's seven columns")
    dest = p.add_mutually_exclusive_group()
    dest.add_argument("--out", type=Path, help="create a new output directory")
    dest.add_argument("--check", action="store_true", help="compare saved examples without writing")
    p.add_argument("--enforce", action="store_true", help="exit 1 for any diagnostic flag")
    args = p.parse_args(argv)
    if args.check and args.input:
        p.error("--check uses the three published CSVs")
    try:
        data = build(args.input)
        files = outputs(data)
        if args.check:
            for name, raw in files.items():
                if (ROOT / name).read_bytes() != raw:
                    raise ValueError(f"{name} differs from rebuilt output")
            print("PASS | mix.json and BRIEF.md reproduced")
        elif args.out:
            args.out.mkdir(parents=True, exist_ok=False)
            for name, raw in files.items():
                (args.out / name).write_bytes(raw)
        else:
            print(files["BRIEF.md"].decode(), end="")
        if args.enforce and any(r["flags"] for r in data.values()):
            for name, row in data.items():
                if row["flags"]:
                    print(name, *row["flags"], file=sys.stderr)
            return 1
    except (ValueError, OSError, csv.Error, sqlite3.Error, OverflowError) as exc:
        print(f"mix: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
