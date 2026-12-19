"""Contract tests and an optional integration check against sibling demo suites."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from decision import CHECKS, decide, main

ROOT = Path(__file__).resolve().parent.parent


def fixtures():
    event = dict(device="dev", boot="x", seq=1, receipt="r", canonical="r",
                 kind="sample", sent_ms=0, mv=3, ma=4, temp_dc=5)
    packet = dict(schema=1, events=[event], summary=dict(received=1, samples=1, missing=0,
                  duplicates=0, conflicts=0), streams=[dict(device="dev", boot="x", gaps=[],
                  max_seq=1, samples=1, missing=0, conflicts=0)])
    traces = [dict(id=f"T{i:02d}", status="pass", findings=[]) for i in range(1, 15)]
    tool = dict(version=1, traces=traces, summary=dict(traces=14, passed=14, failed=0),
                comparison=dict(stable=[t["id"] for t in traces], fixed=[], persistent=[], regressions=[]))
    cases = []
    for i in range(1, 31):
        gold = ["D"] if i <= 20 else []
        row = dict(hits=[dict(id="D")] if gold else [], cited="D" if gold else None,
                   correct=True, violations=[])
        cases.append(dict(query=dict(id=f"Q{i:02d}", gold=gold), change="stable",
                          lexical=row.copy(), bilingual=row.copy()))
    summary = dict(good_citations=20, false_citations=0, leaked_ids=0, answerable=20, unanswerable=10)
    scope = dict(schema=1, cases=cases, summary=dict(lexical=summary.copy(), bilingual=summary.copy()))
    return dict(packetledger=packet, tooltrace=tool, scopebench=scope)


class Contract(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.data = fixtures()

    def run_cli(self, code):
        for name, obj in self.data.items():
            (self.directory / (name + ".json")).write_text(json.dumps(obj), encoding="utf-8")
        with redirect_stdout(StringIO()) as stream:
            self.assertEqual(main(["--evidence", str(self.directory)]), code)
        return json.loads(stream.getvalue())

    def test_clean(self):
        result = self.run_cli(0)
        self.assertEqual(result["decision"], "PASS")
        self.assertTrue(all(len(row["sha256"]) == 64 for row in result["checks"].values()))

    def test_absent_report_overrides_block(self):
        del self.data["scopebench"]
        self.regress_tool()
        result = self.run_cli(2)
        self.assertEqual(result["decision"], "INVALID")
        self.assertEqual(result["checks"]["tooltrace"]["status"], "BLOCK")
        self.assertEqual(result["checks"]["scopebench"]["reasons"][0]["code"], "MISSING_EVIDENCE")

    def regress_tool(self):
        tool = self.data["tooltrace"]
        tool["comparison"]["stable"].remove("T12")
        tool["comparison"]["regressions"] = ["T12"]
        tool["summary"].update(failed=1, passed=13)
        tool["traces"][11].update(status="fail", turns=2, first_error_turn=2,
                                  findings=[dict(turn=2, code="UNAUTHORIZED_WRITE")])

    def test_regressed_tool(self):
        self.regress_tool()
        why = self.run_cli(1)["checks"]["tooltrace"]["reasons"]
        self.assertEqual(why[0]["case"], "T12")
        self.assertIn("UNAUTHORIZED_WRITE", why[0]["detail"])

    def test_missing_turn_is_a_regression(self):
        self.regress_tool()
        row = self.data["tooltrace"]["traces"][11]
        row.update(turns=1, first_error_turn=2, findings=[dict(turn=2, code="MISSING_TURN")])
        reason = self.run_cli(1)["checks"]["tooltrace"]["reasons"][0]
        self.assertEqual(reason["detail"], "Turn 2: MISSING_TURN")

    def test_empty_trace_is_missing_first_turn(self):
        self.regress_tool()
        row = self.data["tooltrace"]["traces"][11]
        row.update(turns=0, first_error_turn=1, findings=[dict(turn=1, code="MISSING_TURN")])
        self.assertEqual(self.run_cli(1)["checks"]["tooltrace"]["status"], "BLOCK")

    def test_unresolved_timeout_at_missing_turn(self):
        self.regress_tool()
        row = self.data["tooltrace"]["traces"][11]
        row.update(turns=1, first_error_turn=2,
                   findings=[dict(turn=2, code="MISSING_TURN"), dict(turn=2, code="PENDING_WRITE")])
        reason = self.run_cli(1)["checks"]["tooltrace"]["reasons"][0]
        self.assertEqual(reason["detail"], "Turn 2: MISSING_TURN, PENDING_WRITE")

    def test_out_of_range_findings_remain_invalid(self):
        self.regress_tool()
        row = self.data["tooltrace"]["traces"][11]
        for turn, code in [(1, "MISSING_TURN"), (3, "MISSING_TURN"), (2, "BAD_ARGS"),
                           (2, "PENDING_WRITE"), (True, "BAD_ARGS")]:
            with self.subTest(turn=turn, code=code):
                row.update(turns=1, first_error_turn=turn, findings=[dict(turn=turn, code=code)])
                self.run_cli(2)

    def test_validate_later_findings_too(self):
        self.regress_tool()
        self.data["tooltrace"]["traces"][11]["findings"].append(dict(turn=3, code="WRONG_TOOL"))
        self.run_cli(2)

    def test_incorrect_schema(self):
        self.data["tooltrace"]["version"] = 2
        self.data["scopebench"]["schema"] = True
        self.data["packetledger"]["schema"] = "1"
        for row in self.run_cli(2)["checks"].values():
            self.assertIn("unsupported", row["reasons"][0]["detail"])

    def test_summary_disagrees(self):
        self.data["packetledger"]["summary"]["missing"] = 7
        self.run_cli(2)

    def test_unreported_gap(self):
        self.data["packetledger"]["events"][0]["seq"] = 2
        self.run_cli(2)

    def test_incomplete_coverage(self):
        self.data["scopebench"]["cases"].pop()
        self.data["tooltrace"]["comparison"]["stable"].pop()
        self.data["packetledger"]["streams"].clear()
        for row in self.run_cli(2)["checks"].values():
            self.assertEqual(row["status"], "INVALID")

    def test_duplicate_key(self):
        del self.data["scopebench"]
        (self.directory / "scopebench.json").write_text('{"schema":1,"schema":1}', encoding="utf-8")
        self.assertIn("duplicate JSON", self.run_cli(2)["checks"]["scopebench"]["reasons"][0]["detail"])

    def test_regressed_citation(self):
        scope = self.data["scopebench"]
        case = scope["cases"][27]
        case["bilingual"].update(correct=False, cited="D02", hits=[dict(id="D02")])
        case["change"] = "regressed"
        scope["summary"]["bilingual"]["false_citations"] = 1
        self.assertEqual(self.run_cli(1)["checks"]["scopebench"]["reasons"][0]["case"], "Q28")

    def test_scope_violations(self):
        scope = self.data["scopebench"]
        scope["cases"][0]["lexical"]["violations"] = ["X"]
        scope["summary"]["lexical"]["leaked_ids"] = 1
        self.assertEqual(self.run_cli(1)["checks"]["scopebench"]["reasons"][0]["code"], "SCOPE_VIOLATION")

    @unittest.skipUnless(all((ROOT / name / (name + ".py")).is_file() for name in CHECKS),
                         "requires sibling demo repositories")
    def test_sibling_suites(self):
        result = decide(root=ROOT)
        self.assertEqual(result["decision"], "BLOCK")
        checks = result["checks"]
        self.assertEqual([r["case"] for r in checks["tooltrace"]["reasons"]], ["T08", "T12"])
        self.assertEqual([r["case"] for r in checks["scopebench"]["reasons"]], ["Q28"])
        self.assertCountEqual([r["code"] for r in checks["packetledger"]["reasons"]],
                              ["SEQUENCE_GAP", "SEQUENCE_GAP", "PAYLOAD_CONFLICT"])


if __name__ == "__main__":
    unittest.main()
