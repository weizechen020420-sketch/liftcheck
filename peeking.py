"""A reproducible optional-stopping lab for symmetric Bernoulli A/B designs."""
import argparse
from bisect import bisect_right
from functools import lru_cache
import json
from math import comb, fsum, sqrt
from pathlib import Path
from random import Random

HERE = Path(__file__).resolve().parent
BATCH = 100  # new users per arm between the finest looks
STEPS = 20
PLANS = (1, 2, 4, 5, 10, 20)
TRIALS = 20000
SEED = 4187


@lru_cache(None)
def boundary(n, looks=1):
    """Smallest d>0 with Pr(|Bin(2n,.5)-n| >= d) <= 1/(20*looks).

    Integer arithmetic includes equality, even on a discrete test boundary.
    Returns n+1 if rejection is impossible.
    """
    if type(n) is not int or n < 1 or type(looks) is not int or looks < 1:
        raise ValueError("sample size and number of looks must be positive integers")
    total = 1 << (2*n)
    mass = comb(2*n, n)
    tail = total - mass
    d = 1
    while tail * (20*looks) > total:
        mass = mass * (n-d+1) // (n+d)
        tail -= 2*mass
        d += 1
    return d


def increment(batch, q):
    """PMF of B successes minus A successes, with p(B)=q and p(A)=1-q."""
    if type(batch) is not int or not 1 <= batch <= BATCH or not 0 < q < 1:
        raise ValueError("invalid increment parameters")
    weights = [comb(2*batch, i) * q**i * (1-q)**(2*batch-i) for i in range(2*batch+1)]
    mass = fsum(weights)
    return [p/mass for p in weights]


def cdf(pmf):
    result = []
    total = 0.0
    for probability in pmf:
        total += probability
        result.append(min(1.0, total))
    result[-1] = 1.0
    return result


def sample_paths(trials, seed, q):
    rng = Random(seed)
    distribution = cdf(increment(BATCH, q))
    for _ in range(trials):
        path = []
        d = 0
        for _ in range(STEPS):
            d += bisect_right(distribution, rng.random()) - BATCH
            path.append(d)
        yield path


def schedule(looks, adjusted):
    if looks not in PLANS:
        raise ValueError("unknown schedule")
    return [(step, boundary(BATCH*step, looks if adjusted else 1))
            for step in range(STEPS//looks, STEPS+1, STEPS//looks)]


def crossing(path, plan):
    """Return the first scheduled crossing, using a one-based batch index."""
    for step, d in plan:
        if abs(path[step-1]) >= d:
            return step
    return None


def propagate(plan, pmf):
    """Convolve the surviving mass and absorb both tails at scheduled looks.

    No simulation paths used here. Values are floating-point probabilities.
    """
    batch = (len(pmf)-1)//2
    previous = [1.0]
    events = []
    thresholds = dict(plan)
    for step in range(1, plan[-1][0]+1):
        current = [0.0] * (len(previous) + 2*batch)
        for i, mass in enumerate(previous):
            if mass:
                for k, p in enumerate(pmf):
                    current[i+k] += mass*p
        if step in thresholds:
            center = len(current)//2
            cut = thresholds[step]
            trim = max(0, center-cut+1)
            events.append(fsum(current[:trim]) + fsum(current[len(current)-trim:]))
            if trim:
                current = current[trim:-trim]
        previous = current
    if abs(fsum(previous) + fsum(events) - 1) > 1e-11:
        raise ArithmeticError("probability mass was not conserved")
    return events


def interval(hits, trials):
    """Wilson 95% interval for the Monte Carlo rejection fraction."""
    z = 1.959963984540054
    midpoint = hits + z*z/2
    half = z * sqrt(hits*(trials-hits)/trials + z*z/4)
    return [round(max(0, midpoint-half)/(trials+z*z), 8),
            round(min(trials+z*z, midpoint+half)/(trials+z*z), 8)]


def summarize(paths, plan, pmf):
    first = dict.fromkeys([step for step, _ in plan], 0)
    transient = 0
    end = boundary(BATCH*STEPS)
    for path in paths:
        hit = crossing(path, plan)
        if hit is not None:
            first[hit] += 1
            transient += abs(path[-1]) < end
    hits = sum(first.values())
    spent = sum(step * count for step, count in first.items()) + (len(paths)-hits)*STEPS
    theory = propagate(plan, pmf)
    return dict(steps=list(first), thresholds=[d for _, d in plan], first_hits=list(first.values()),
                rejection_count=hits, lost_at_fixed_end=transient,
                mean_per_arm=round(BATCH*spent/len(paths), 3),
                mc_interval=interval(hits, len(paths)),
                first_probabilities=[round(v, 10) for v in theory],
                rejection_probability=round(fsum(theory), 10))


def experiment(q, trials, seed):
    paths = list(sample_paths(trials, seed, q))
    # All schedules and rules replay identical paths in this scenario.
    pmf = increment(BATCH, q)
    fixed = summarize(paths, schedule(1, False), pmf)
    rows = []
    for looks in PLANS:
        raw, adjusted = schedule(looks, False), schedule(looks, True)
        example = next((i for i, path in enumerate(paths)
                        if crossing(path, raw) and not crossing(path, schedule(1, False))), 0)
        rows.append(dict(looks=looks, raw=summarize(paths, raw, pmf),
                         adjusted=summarize(paths, adjusted, pmf),
                         example_id=example+1, example=paths[example]))
    return dict(p_a=round(1-q, 2), p_b=q, seed=seed, fixed=fixed, rows=rows)


def simulate(trials=TRIALS, seed=SEED):
    if type(trials) is not int or not 1 <= trials <= 100000:
        raise ValueError("trials must be between 1 and 100000")
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise ValueError("seed must be an unsigned 32-bit integer")
    return dict(schema=1, synthetic=True, trials=trials, batch=BATCH, steps=STEPS,
                null=experiment(.50, trials, seed), effect=experiment(.52, trials, seed+1))


def render(report):
    template = (HERE / "peeking.tmpl").read_text(encoding="utf-8")
    if template.count("__EXPERIMENT__") != 1:
        raise ValueError("missing or duplicate experiment placeholder")
    payload = json.dumps(report, separators=(",", ":"), allow_nan=False)
    return template.replace("__EXPERIMENT__", payload.replace("<", r"\u003c"))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--trials", type=int, default=TRIALS, help="replications per scenario")
    p.add_argument("--seed", type=int, default=SEED, help="null seed, incremented for effect")
    p.add_argument("--out", type=Path, default=Path("build"))
    p.add_argument("--check", action="store_true", help="compare to saved files without writing")
    args = p.parse_args(argv)
    try:
        result = simulate(args.trials, args.seed)
        outputs = {"peeking.json": json.dumps(result, indent=2, allow_nan=False)+"\n",
                   "peeking.html": render(result)}
        if args.check:
            for name, content in outputs.items():
                if (HERE / name).read_bytes() != content.encode("utf-8"):
                    p.exit(1, f"{name} differs from saved example\n")
        else:
            args.out.mkdir(exist_ok=True, parents=True)
            for name, content in outputs.items():
                (args.out / name).write_bytes(content.encode("utf-8"))
    except (ValueError, OSError) as exc:
        p.error(str(exc))
    for case in ("null", "effect"):
        row = result[case]["rows"][-1]
        print(case, "| fixed / 20 looks / 20 adjusted")
        for a in (result[case]["fixed"], row["raw"], row["adjusted"]):
            print(f"{a['rejection_count']}/{args.trials} | recursion {a['rejection_probability']:.4%}")


if __name__ == "__main__":
    main()
