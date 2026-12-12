"""An offline release gate for two-arm, user-randomized support experiments."""
import argparse
import csv
import hashlib
import json
import math
import statistics
import sys
from collections import defaultdict
from dataclasses import astuple, dataclass
from pathlib import Path
from typing import Iterable, Optional


@dataclass(frozen=True)
class Exposure:
    user_id: str
    arm: str
    segment: str
    closed: int
    reopened: int
    cost_fen: int
    hours_observed: int

    @property
    def reopen(self):
        return self.reopened

    @property
    def durable(self):
        return self.closed - self.reopened


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    direction: str
    limit: Optional[float]


METRICS = (
    Metric("durable", "48 小时解决率", "higher", 0.01),
    Metric("closed", "首次关单率", "higher", None),
    Metric("reopen", "重开用户率", "lower", 0.01),
    Metric("cost", "人均服务成本", "lower", 0.05),
)
FIELDS = tuple(Exposure.__annotations__)
Z = statistics.NormalDist().inv_cdf(0.975)
MIN_PER_ARM = 200
SRM_ALPHA = 0.001


def read_csv(path: Path):
    """Accept one record per randomized user, with complete 48-hour outcomes."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, strict=True)
        if sorted(reader.fieldnames or ()) != sorted(FIELDS):
            raise ValueError(f"需要以下列且每列只出现一次：{', '.join(FIELDS)}")
        for data in reader:
            if None in data or any(v is None or not v.strip() for v in data.values()):
                raise ValueError(f"第 {reader.line_num} 行含空字段或多余字段")
            try:
                values = [data[key].strip() for key in FIELDS]
                row = Exposure(*values[:3], *map(int, values[3:]))
            except ValueError as exc:
                raise ValueError(f"第 {reader.line_num} 行含非整数数值") from exc
            yield row


def group_users(rows: Iterable[Exposure]):
    users = set()
    overall = {"A": [], "B": []}
    segments = defaultdict(lambda: {"A": [], "B": []})
    for i, row in enumerate(rows, 1):
        if row.user_id in users:
            raise ValueError(f"记录 {i} 的用户已出现，无法作为独立观测")
        users.add(row.user_id)
        if row.arm not in overall:
            raise ValueError(f"记录 {i} 的 arm 只能是 A 或 B")
        if row.closed not in (0, 1) or not 0 <= row.reopened <= row.closed:
            raise ValueError(f"记录 {i} 的关单与重开标记矛盾")
        if not 0 <= row.cost_fen <= 10**10:
            raise ValueError(f"记录 {i} 的成本超出范围")
        if row.hours_observed < 48:
            raise ValueError(f"记录 {i} 的观察期不足 48 小时")
        if len(row.segment) > 64 or not row.segment.isprintable():
            raise ValueError(f"记录 {i} 的分群名称过长或含控制字符")
        overall[row.arm].append(row)
        segments[row.segment][row.arm].append(row)
    if min(map(len, overall.values())) < 2:
        raise ValueError("A、B 组各至少需要两名用户")
    return overall, segments


def srm_pvalue(a, b):
    """Pearson chi-square goodness-of-fit, one degree of freedom, 1:1 design."""
    return math.erfc(abs(b - a) / math.sqrt(2 * (a + b)))


def wilson(x, n):
    p = x / n
    denom = 1 + Z * Z / n
    center = (p + Z * Z / (2 * n)) / denom
    radius = Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n)) / denom
    return max(0.0, center - radius), min(1.0, center + radius)


def proportions(xa, na, xb, nb):
    """Newcombe hybrid score interval for the independent difference B minus A."""
    a, b = xa / na, xb / nb
    la, ua = wilson(xa, na)
    lb, ub = wilson(xb, nb)
    lo = b - a - math.hypot(b - lb, ua - a)
    hi = b - a + math.hypot(ub - b, a - la)
    return a, b, lo, hi


def costs(a, b):
    """Independent-means normal interval using two separate sample variances."""
    a_fen = [r.cost_fen for r in a]
    b_fen = [r.cost_fen for r in b]
    ma, mb = statistics.mean(a_fen) / 100, statistics.mean(b_fen) / 100
    variance = statistics.variance(a_fen) / len(a) + statistics.variance(b_fen) / len(b)
    half = Z * math.sqrt(variance) / 100
    # Fixed prices have an exact integer difference, even for large amounts.
    if variance == 0:
        gap = (b_fen[0] - a_fen[0]) / 100
        return ma, mb, gap, gap
    return ma, mb, mb - ma - half, mb - ma + half


def grade(spec, lo, hi):
    if spec.limit is None:
        return "info"
    # A difference such as 0.25 - 0.20 may round below a strict 0.05 boundary.
    if any(math.isclose(edge, spec.limit, rel_tol=0.0, abs_tol=1e-12) for edge in (lo, hi)):
        return "uncertain"
    if spec.direction == "higher":
        passed, failed = lo > spec.limit, hi < spec.limit
    else:
        passed, failed = hi < spec.limit, lo > spec.limit
    return "pass" if passed else "fail" if failed else "uncertain"


def compare(a, b, diagnostic=False):
    result = []
    for spec in METRICS:
        if spec.key == "cost":
            ma, mb, lo, hi = costs(a, b)
        else:
            xa, xb = (sum(getattr(r, spec.key) for r in arm) for arm in (a, b))
            ma, mb, lo, hi = proportions(xa, len(a), xb, len(b))
        result.append({
            "key": spec.key,
            "label": spec.label, "a": ma, "b": mb, "delta": lo if lo == hi else mb - ma,
            "lo": lo, "hi": hi, "limit": spec.limit, "direction": spec.direction,
            "status": "info" if diagnostic else grade(spec, lo, hi),
        })
    return result


def decide(metrics, n_a, n_b, p):
    if min(n_a, n_b) < MIN_PER_ARM:
        return "HOLD", [f"每组至少需要 {MIN_PER_ARM} 名用户，当前仅供观察"]
    if p < SRM_ALPHA:
        return "INVALID", ["分流显著偏离 1∶1，先核查随机分组和样本漏记"]
    failed = [m["label"] for m in metrics if m["status"] == "fail"]
    if failed:
        return "BLOCK", [f"{label}的区间完全落在不可接受的一侧" for label in failed]
    uncertain = [m["label"] for m in metrics if m["status"] == "uncertain"]
    if uncertain:
        return "HOLD", [f"{label}的区间触及决策边界" for label in uncertain]
    return "SHIP", ["解决率提升超过 1 个百分点，重开和成本均在容忍范围内"]


def analyze(rows, name="导入数据", synthetic=False):
    overall, groups = group_users(rows)
    na, nb = len(overall["A"]), len(overall["B"])
    p = srm_pvalue(na, nb)
    metrics = compare(overall["A"], overall["B"])
    decision, reasons = decide(metrics, na, nb, p)
    segments, omitted = [], []
    for label, arms in sorted(groups.items()):
        if min(map(len, arms.values())) < 2:
            omitted.append(label)
            continue
        segments.append({"name": label, "n_a": len(arms["A"]), "n_b": len(arms["B"]),
                         "metrics": compare(arms["A"], arms["B"], diagnostic=True)})
    if omitted:
        reasons.append(f"分群明细略去 {len(omitted)} 个单组不足两人的分群，总体统计仍保留全部用户")
    return {"name": name, "synthetic": synthetic, "decision": decision, "reasons": reasons,
            "srm_p": p, "n_a": na, "n_b": nb, "metrics": metrics, "segments": segments,
            "omitted_segments": omitted}


SCENARIOS = {"early": "过早关单", "knowledge": "知识库改版", "skew": "分流偏差"}


def simulate(scenario, n=10000):
    """Paired synthetic worlds. Only assignment and treatment policy can change."""
    if scenario not in SCENARIOS:
        raise ValueError(f"未知场景 {scenario}")
    for i in range(n):
        uid = f"u{i:05d}"
        digest = hashlib.sha256(f"liftcheck-v1/{uid}".encode("ascii")).digest()
        arm = "B" if int.from_bytes(digest[:2], "big") / 65536 < (
            0.58 if scenario == "skew" else 0.5) else "A"
        tier = 0 if digest[2] < 115 else 1 if digest[2] < 192 else 2
        segment = ("使用咨询", "支付异常", "退换货")[tier]
        close = (0.72, 0.53, 0.40)[tier]
        reopen = (0.03, 0.05, 0.09)[tier]
        if arm == "B":
            if scenario == "early":
                close += (0.13, 0.20, 0.25)[tier]
                reopen += (0.06, 0.11, 0.17)[tier]
            else:
                close += (0.06, 0.10, 0.08)[tier]
                reopen -= 0.012
        # The three outcomes are mutually exclusive: reopened, durable, still open.
        draw = int.from_bytes(digest[3:7], "big") / 2**32
        closed, reopened = int(draw < close), int(draw < reopen)
        cost = 20 + 15 * tier + digest[7] % 20 + 4 * (arm == "B")
        cost += 180 * (1 - closed) + 120 * reopened
        yield Exposure(uid, arm, segment, closed, reopened, cost, 48)


def save_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows(map(astuple, rows))


def render(reports):
    template = Path(__file__).with_name("dashboard.tmpl").read_text(encoding="utf-8")
    payload = json.dumps(reports, ensure_ascii=True, allow_nan=False).replace("<", "\\u003c")
    if template.count("__REPORTS__") != 1:
        raise ValueError("dashboard.tmpl 模板中的数据占位符不完整")
    return template.replace("__REPORTS__", payload)


def export(reports, out):
    html = render(reports)
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / "report.json").write_text(
        json.dumps(reports, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    with (out / "metrics.csv").open("w", encoding="utf-8", newline="") as handle:
        columns = ["experiment", "decision", *reports[0]["metrics"][0]]
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        for report in reports:
            for metric in report["metrics"]:
                writer.writerow(dict(metric, experiment=report["name"], decision=report["decision"]))


def demo_chart(report):
    """A static view of the first demo for Markdown readers without JavaScript."""
    head = """<svg xmlns="http://www.w3.org/2000/svg" width="960" height="306"
    viewBox="0 0 960 306" font-family="Arial, sans-serif" role="img">
<title>Early closure experiment. Change in percentage points, B minus A.</title>
<rect width="960" height="306" rx="20" fill="#13213b"/>
<g fill="#fff">
<text x="34" y="42" font-size="20" font-weight="bold">Early closure</text>
<text x="34" y="67" font-size="14" fill="#bbcbeb">B − A in percentage points · 95% confidence intervals</text>
<text x="924" y="43" text-anchor="end" fill="#ffb9a8" font-size="18" font-weight="bold">__DECISION__</text>
"""
    lines = [head.replace("__DECISION__", report["decision"])]
    for x in range(0, 21, 5):
        offset = 240 + 24 * x
        lines.append(f'<path d="M{offset} 94v152" stroke="#384864"/>')
        lines.append(f'<text x="{offset}" y="269" text-anchor="middle" fill="#bbcbeb">{x}</text>')
    specs = [("First contact closed", 1, "#adc4ff"), ("Resolved at 48h", 0, "#73dcc4"),
             ("Reopened", 2, "#ffb9a8")]
    for i, (name, index, color) in enumerate(specs):
        metric = report["metrics"][index]
        y = 118 + 52 * i
        left, center, right = (240 + 2400 * metric[k] for k in ("lo", "delta", "hi"))
        effect = 100 * metric["delta"]
        lines.append(f'<text x="34" y="{y + 6}" font-size="17">{name}</text>')
        lines.append(f'<path d="M{left:.2f} {y}H{right:.2f}" stroke="{color}" '
                     'stroke-width="5" stroke-linecap="round"/>')
        lines.append(f'<circle cx="{center:.2f}" cy="{y}" r="8" fill="{color}"/>')
        lines.append(f'<text x="924" y="{y + 6}" text-anchor="end" fill="{color}" '
                     f'font-size="19" font-weight="bold">{effect:+.2f} pp</text>')
        if metric["limit"] is not None:
            limit = 240 + 2400 * metric["limit"]
            lines.append(f'<path d="M{limit:.2f} {y - 17}v34" stroke="#ffd678" '
                         'stroke-width="2" stroke-dasharray="5 3"/>')
    lines.append('<text x="924" y="269" text-anchor="end" fill="#ffd678" '
                 'font-size="14">Threshold +1 pp</text></g></svg>')
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="command", required=True)
    demo = modes.add_parser("demo", help="run three synthetic experiments")
    demo.add_argument("--out", type=Path, default=Path("demo"))
    run = modes.add_parser("analyze", help="analyze one 1:1 user-randomized experiment")
    run.add_argument("input", type=Path)
    run.add_argument("--out", type=Path, default=Path("report"))
    run.add_argument("--check", action="store_true", help="exit 1 unless decision is SHIP")
    args = parser.parse_args(argv)
    try:
        if args.command == "demo":
            args.out.mkdir(parents=True, exist_ok=True)
            reports = []
            for code, name in SCENARIOS.items():
                path = args.out / f"{code}.csv"
                save_csv(path, simulate(code))
                reports.append(analyze(read_csv(path), name, synthetic=True))
            (args.out / "early.svg").write_text(demo_chart(reports[0]), encoding="utf-8")
        else:
            if any(args.input.resolve() == (args.out / f).resolve()
                   for f in ("metrics.csv", "report.json", "index.html")):
                raise ValueError("输入文件与输出文件重名，请更换 --out")
            reports = [analyze(read_csv(args.input))]
        export(reports, args.out)
    except (ValueError, csv.Error, OSError) as exc:
        parser.error(str(exc))
    for report in reports:
        print(f"{report['decision']:7}  {report['name']}  "
              f"A={report['n_a']} B={report['n_b']}  SRM p={report['srm_p']:.3g}")
        for reason in report["reasons"]:
            print("         " + reason)
    print(args.out / "index.html")
    return int(args.command == "analyze" and args.check and reports[0]["decision"] != "SHIP")


if __name__ == "__main__":
    sys.exit(main())
