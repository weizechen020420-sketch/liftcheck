"""Release checks across three independent synthetic suites.

Run only trusted checkouts with --root. Use --evidence to read existing JSON
without executing any suite. Hashes identify bytes, not the publisher.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

EXIT = {"PASS": 0, "BLOCK": 1, "INVALID": 2}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def reason(code, case, detail):
    return dict(code=code, case=case, detail=detail)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def nonfinite(token):
    raise ValueError(f"non-finite JSON constant: {token}")


def counts(summary, **actual):
    for field, expected in actual.items():
        require(type(summary[field]) is int and summary[field] == expected,
                f"inconsistent count: {field}")


def check_ids(ids, prefix, size):
    require(Counter(ids) == Counter(f"{prefix}{i:02d}" for i in range(1, size + 1)),
            f"expected complete {prefix}01–{prefix}{size} suite, no duplicate IDs")


def packet(data):
    """Reconstruct final gaps from receipts, not transient gaps during backfill."""
    issues = []
    streams = {(s["device"], s["boot"]): s for s in data["streams"]}
    require(len(streams) == len(data["streams"]) > 0, "missing or duplicate streams")
    seen = {key: {} for key in streams}
    conflicts = Counter()
    receipts = set()
    for event in data["events"]:
        key = (event["device"], event["boot"])
        seq = event["seq"]
        rid = event["receipt"]
        require(type(seq) is int and seq > 0 and rid not in receipts, "bad sequence or receipt")
        receipts.add(rid)
        payload = tuple(event[name] for name in ("sent_ms", "mv", "ma", "temp_dc"))
        first, original = seen[key].setdefault(seq, (rid, payload))
        kind = "sample" if first == rid else ("duplicate" if original == payload else "conflict")
        require(event["canonical"] == first and event["kind"] == kind, "receipt classification mismatch")
        if kind == "conflict":
            conflicts[key] += 1
            issues.append(reason("PAYLOAD_CONFLICT", f"{key[0]}/{key[1]}/{seq}",
                                 f"Conflicting payloads: {first} and {rid}"))
    missing = 0
    for key, stream in streams.items():
        numbers = sorted(seen[key])
        require(numbers, "stream without receipts")
        gaps = [[a + 1, b - 1] for a, b in zip([0] + numbers, numbers) if b > a + 1]
        require(stream["gaps"] == gaps, "reported gaps disagree with receipts")
        n = numbers[-1] - len(numbers)
        missing += n
        counts(stream, samples=len(numbers), missing=n, conflicts=conflicts[key], max_seq=numbers[-1])
        for start, end in gaps:
            interval = str(start) if start == end else f"{start}-{end}"
            issues.append(reason("SEQUENCE_GAP", "/".join(key), f"Missing sequence {interval}"))
    samples = sum(map(len, seen.values()))
    n_conflict = sum(conflicts.values())
    counts(data["summary"], received=len(receipts), samples=samples, missing=missing,
           conflicts=n_conflict, duplicates=len(receipts) - samples - n_conflict)
    return issues


def first_error(row):
    """Tooltrace reports a missing step at the first *unobserved* turn.

    A pending write can be recorded at that same position when replay ends.
    Ordinary findings still have to refer to a turn in the recorded trace.
    """
    identifier = row["id"]
    turns, findings = row["turns"], row["findings"]
    require(type(turns) is int and turns >= 0, f"invalid turn count: {identifier}")
    missing = sum(item["code"] == "MISSING_TURN" for item in findings)
    require(missing <= 1, f"duplicate missing turn: {identifier}")
    for item in findings:
        pos, code = item["turn"], item["code"]
        require(type(pos) is int and isinstance(code, str) and code.strip(),
                f"invalid finding: {identifier}")
        if code == "MISSING_TURN" or (missing and code == "PENDING_WRITE"):
            valid = pos == turns + 1
        else:
            valid = 1 <= pos <= turns
        require(valid, f"invalid finding turn: {identifier}")
    turn = min(item["turn"] for item in findings)
    require(type(row["first_error_turn"]) is int and row["first_error_turn"] == turn,
            f"first error mismatch: {identifier}")
    return turn


def tools(data):
    issues = []
    rows, groups = data["traces"], data["comparison"]
    check_ids([t["id"] for t in rows], "T", 14)
    names = ("regressions", "persistent", "fixed", "stable")
    check_ids([item for group in names for item in groups[group]], "T", 14)
    failed = set(groups["regressions"] + groups["persistent"])
    counts(data["summary"], traces=len(rows), passed=len(rows)-len(failed), failed=len(failed))
    for row in rows:
        identifier = row["id"]
        bad = identifier in failed
        require(isinstance(row["findings"], list) and bool(row["findings"]) == bad and
                row["status"] == ("fail" if bad else "pass"),
                f"status disagrees with comparison: {identifier}")
        if bad:
            turn = first_error(row)
            if identifier in groups["regressions"]:
                codes = ", ".join(f["code"] for f in row["findings"] if f["turn"] == turn)
                issues.append(reason("TOOL_REGRESSION", identifier, f"Turn {turn}: {codes}"))
    return issues


def retrieval(data):
    issues = []
    cases = data["cases"]
    check_ids([c["query"]["id"] for c in cases], "Q", 30)
    positive = sum(bool(c["query"]["gold"]) for c in cases)
    require(positive == 20, "expected 20 answerable and 10 unsupported queries")
    for mode in ("lexical", "bilingual"):
        good = false = leaks = 0
        for case in cases:
            query, row = case["query"], case[mode]
            gold, ref = query["gold"], row["cited"]
            require(isinstance(gold, list) and isinstance(row["violations"], list), "invalid labels")
            if ref is not None:
                require(row["hits"] and ref == row["hits"][0]["id"], "citation has no top-ranked evidence")
            ok = ref in gold if gold else ref is None
            require(row["correct"] is ok, f"incorrect label: {query['id']}")
            good += bool(gold) and ok
            false += not gold and not ok
            leaks += len(row["violations"])
            if row["violations"]:
                issues.append(reason("SCOPE_VIOLATION", query["id"], f"Out-of-scope result in {mode}"))
        counts(data["summary"][mode], answerable=positive, unanswerable=len(cases)-positive,
               good_citations=good, false_citations=false, leaked_ids=leaks)
    for case in cases:
        before, after = case["lexical"]["correct"], case["bilingual"]["correct"]
        expected = ("fixed" if after else "regressed") if before != after else ("stable" if after else "miss")
        require(case["change"] == expected, "inconsistent change classification")
        if expected == "regressed":
            target = ", ".join(case["query"]["gold"]) or "abstain"
            actual = case["bilingual"]["cited"] or "abstain"
            issues.append(reason("CITATION_REGRESSION", case["query"]["id"],
                                 f"Expected {target}, got {actual}"))
    return issues


CHECKS = {"packetledger": packet, "tooltrace": tools, "scopebench": retrieval}


def run_suite(root, name, out):
    commands = {
        "packetledger": (["replay", "samples.jsonl", "--out", str(out)], "report.json"),
        "tooltrace": (["traces.jsonl", "--policy", "policy.json", "--baseline", "baseline.jsonl",
                       "--json", str(out / "report.json")], "report.json"),
        "scopebench": (["--out", str(out)], "results.json"),
    }
    args, filename = commands[name]
    out.mkdir()
    subprocess.run([sys.executable, "-B", name + ".py"] + args, cwd=root / name,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60, check=True)
    return out / filename


def decide(root=None, evidence=None):
    checks = {}
    if root is None:
        root = Path(__file__).resolve().parent.parent
    with TemporaryDirectory() as tmp:
        for name, validator in CHECKS.items():
            digest = None
            try:
                path = (Path(evidence) / (name + ".json") if evidence is not None else
                        run_suite(Path(root), name, Path(tmp) / name))
                raw = path.read_bytes()
                digest = hashlib.sha256(raw).hexdigest()
                report = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=nonfinite)
                field = "version" if name == "tooltrace" else "schema"
                require(type(report[field]) is int and report[field] == 1, f"unsupported {field}, expected 1")
                reasons = validator(report)
                status = "BLOCK" if reasons else "PASS"
            except (ValueError, TypeError, KeyError, IndexError, RecursionError, OSError,
                    subprocess.SubprocessError) as exc:
                status = "INVALID"
                code = ("MISSING_EVIDENCE" if isinstance(exc, FileNotFoundError) else
                        "SUITE_FAILED" if isinstance(exc, subprocess.SubprocessError) else "INVALID_EVIDENCE")
                reasons = [reason(code, name, f"{type(exc).__name__}: {exc}")]
            checks[name] = dict(status=status, sha256=digest, reasons=reasons)
    decision = max((v["status"] for v in checks.values()), key=EXIT.get)
    return dict(schema=1, decision=decision, scope="Independent synthetic suites; no shared incidents.",
                checks=checks)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent,
                        help="Parent directory of the three trusted checkouts")
    source.add_argument("--evidence", type=Path, help="Directory of three existing JSON reports")
    args = parser.parse_args(argv)
    result = decide(args.root, args.evidence)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return EXIT[result["decision"]]


if __name__ == "__main__":
    sys.exit(main())
