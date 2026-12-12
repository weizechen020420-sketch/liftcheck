"""Produce the four-stage review from three trusted checkouts and three A/B fixtures."""
import argparse
import json
from pathlib import Path
import sys

from decision import decide, EXIT
from liftcheck import analyze, read_csv, SCENARIOS

HERE = Path(__file__).resolve().parent


def combine(technical, experiment):
    if technical not in EXIT or experiment not in {"HOLD", "BLOCK", "SHIP", "INVALID"}:
        raise ValueError("Unknown decision")
    if "INVALID" in (technical, experiment):
        return "INVALID"
    return experiment if technical == "PASS" else "BLOCK"


def build(root):
    result = decide(root=root)
    rows = []
    for stem, name in SCENARIOS.items():
        run = analyze(read_csv(HERE / (stem + ".csv")), name, synthetic=True)
        run["release"] = combine(result["decision"], run["decision"])
        rows.append(run)
    result["experiments"] = rows
    return result


def render(report):
    raw = json.dumps(report, ensure_ascii=False, allow_nan=False)
    template = (HERE / "review.tmpl").read_text(encoding="utf-8")
    return template.replace("__REVIEW_DATA__", raw.replace("<", r"\u003c"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE.parent)
    parser.add_argument("--out", type=Path, default=HERE)
    args = parser.parse_args()
    try:
        report = build(args.root.resolve())
        html = render(report)
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "release.html").write_text(html, encoding="utf-8")
        (args.out / "review.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        print(report["decision"], args.out / "release.html")
        return EXIT[report["decision"]]
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print("INVALID", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
