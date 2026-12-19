"""Recalculate LiftCheck's three published synthetic examples, independently.

Run 'python3 -B audit.py' next to the demo CSVs and reports. No network,
no project imports, no writes. A successful audit can confirm a blocked release.
"""
import argparse
import csv
import json
import math
from collections import Counter
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
CASES = {"early": "过早关单", "knowledge": "知识库改版", "skew": "分流偏差"}
LIMITS = {"durable": 0.01, "closed": None, "reopen": 0.01, "cost": 0.05}
Z = 1.959963984540054
EXPECTED = {
    "packetledger": [("PAYLOAD_CONFLICT", "ESS-01/B/27"), ("SEQUENCE_GAP", "ESS-02/A"),
                     ("SEQUENCE_GAP", "ESS-02/A")],
    "tooltrace": [("TOOL_REGRESSION", "T08"), ("TOOL_REGRESSION", "T12")],
    "scopebench": [("CITATION_REGRESSION", "Q28")],
}


def check(ok, field):
    if not ok:
        raise ValueError(field)


def close(actual, expected, field):
    check(type(actual) in (float, int) and math.isclose(
        actual, expected, abs_tol=0 if field.endswith("srm_p") else 1e-12,
        rel_tol=1e-11), f"{field}: expected {expected}, got {actual!r}")


def unique(pairs):
    obj = dict(pairs)
    check(len(pairs) == len(obj), "duplicate JSON key")
    return obj


def indexed(rows, key, expected, name):
    result = {row[key]: row for row in rows}
    check(set(result) == set(expected) and len(rows) == len(result), f"{name}: unexpected or repeated {key}")
    return result


def read_table(path, fields):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        check(sorted(reader.fieldnames or []) == sorted(fields.split()), f"{path.name}: headers")
        for row in reader:
            check(None not in row and None not in row.values(), f"{path.name}: line {reader.line_num}")
            yield row


def totals(path):
    # Accumulate integer sufficient statistics, including sums of squared cents.
    seen = set()
    arms = {"A": Counter(), "B": Counter()}
    columns = "user_id arm segment closed reopened cost_fen hours_observed"
    for n, row in enumerate(read_table(path, columns), 2):
        user = row["user_id"].strip()
        check(user and user not in seen and row["segment"].strip(), f"{path.name}:{n}: user/segment")
        seen.add(user)
        c, r, f, h = (int(row[k]) for k in ("closed", "reopened", "cost_fen", "hours_observed"))
        check(0 <= r <= c <= 1 and 0 <= f <= 10**10 and h >= 48, f"{path.name}:{n}: outcome")
        arms[row["arm"]].update(n=1, closed=c, reopen=r, durable=c-r, cost=f, square=f*f)
    check(len(seen) == 10000 and min(a["n"] for a in arms.values()) >= 200, f"{path.name}: sample size")
    return arms["A"], arms["B"]


def score_bounds(x, n):
    # Roots of (x - n*p)^2 = z^2*n*p*(1-p), the Wilson score test.
    mid = x + Z*Z / 2
    radius = Z * math.sqrt(x*(n-x)/n + Z*Z/4)
    return (mid-radius)/(n+Z*Z), (mid+radius)/(n+Z*Z)


def estimates(a, b, key):
    x, y = a[key]/a["n"], b[key]/b["n"]
    if key == "cost":
        def variance_of_mean(g):
            n = g["n"]
            return (n*g["square"] - g["cost"]**2) / (n*n*(n-1))
        width = Z * math.sqrt(variance_of_mean(a) + variance_of_mean(b))
        return x/100, y/100, (y-x-width)/100, (y-x+width)/100
    a0, a1 = score_bounds(a[key], a["n"])
    b0, b1 = score_bounds(b[key], b["n"])
    return x, y, y-x-math.hypot(a1-x, y-b0), y-x+math.hypot(x-a0, b1-y)


def audit_case(path, report, table):
    a, b = totals(path)
    tag = path.stem
    check(report["synthetic"] is True, f"{tag}: synthetic flag")
    check((report["n_a"], report["n_b"]) == (a["n"], b["n"]), f"{tag}: group sizes")
    chi_sq = (a["n"]-b["n"])**2 / (a["n"]+b["n"])
    p = math.erfc(math.sqrt(chi_sq / 2))
    close(report["srm_p"], p, tag+".srm_p")
    metrics = indexed(report["metrics"], "key", LIMITS, tag)
    grades = set()
    for key, limit in LIMITS.items():
        name = tag + "." + key
        row = metrics[key]
        exported = table[key]
        x, y, lo, hi = estimates(a, b, key)
        for k, number in dict(a=x, b=y, delta=y-x, lo=lo, hi=hi).items():
            close(row[k], number, f"report.json {name}.{k}")
            close(float(exported[k]), number, f"metrics.csv {name}.{k}")
        direction = "higher" if key in ("durable", "closed") else "lower"
        grade = "info"
        if limit is not None:
            worst, best = (lo-limit, hi-limit) if direction == "higher" else (limit-hi, limit-lo)
            grade = "pass" if worst > 1e-12 else "fail" if best < -1e-12 else "uncertain"
        grades.add(grade)
        check(row["limit"] == limit and exported["limit"] == ("" if limit is None else str(limit)),
              name + ".limit")
        check(row["direction"] == exported["direction"] == direction, name + ".direction")
        check(row["status"] == exported["status"] == grade, name + ".status")
        check(report["decision"] == exported["decision"], name + ".decision")
    decision = ("INVALID" if p < .001 else "BLOCK" if "fail" in grades
                else "HOLD" if "uncertain" in grades else "SHIP")
    check(report["decision"] == decision, tag + ".decision")
    return decision


def audit(folder):
    def read(filename):
        return json.loads((folder / filename).read_text(encoding="utf-8"), object_pairs_hook=unique)
    reports = indexed(read("report.json"), "name", CASES.values(), "report.json")
    review = read("review.json")
    joined = indexed(review["experiments"], "name", CASES.values(), "review.json")
    check(review["decision"] == "BLOCK" and set(review["checks"]) == set(EXPECTED), "engineering decision")
    for suite, expected in EXPECTED.items():
        result = review["checks"][suite]
        actual = Counter((r["code"], r["case"]) for r in result["reasons"])
        check(result["status"] == "BLOCK" and actual == Counter(expected), suite + ": issue list")
    gaps = sorted(r["detail"] for r in review["checks"]["packetledger"]["reasons"]
                  if r["code"] == "SEQUENCE_GAP")
    check(gaps == ["Missing sequence 39", "Missing sequence 7"], "packetledger: gap IDs")
    fields = "experiment decision key label a b delta lo hi limit direction status"
    exported = list(read_table(folder / "metrics.csv", fields))
    check(len(exported) == len(CASES)*len(LIMITS), "metrics.csv: row count")
    outcomes = {}
    for stem, name in CASES.items():
        table = indexed([r for r in exported if r["experiment"] == name], "key", LIMITS, "metrics.csv")
        decision = audit_case(folder / (stem + ".csv"), reports[name], table)
        release = "INVALID" if decision == "INVALID" else "BLOCK"
        check(joined[name] == dict(reports[name], release=release), f"review.json: {name}")
        outcomes[stem] = {"experiment": decision, "release": release}
    return outcomes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=HERE, help="LiftCheck demo directory")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)
    try:
        outcomes = audit(args.directory)
    except (ValueError, KeyError, TypeError, OSError, OverflowError, csv.Error, RecursionError) as error:
        if args.json:
            print(json.dumps({"audit": "FAIL", "error": str(error)}))
        else:
            print("FAIL", error, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"audit": "PASS", "scenarios": outcomes}))
    else:
        print("PASS | 3 synthetic scenarios, 12 overall metrics, 6 recorded engineering issues")
        for stem, item in outcomes.items():
            print(f"{stem:<10} experiment={item['experiment']:<7} release={item['release']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
