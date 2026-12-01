"""Test solvers on Tier I-sized instances. Generates planted instances
(SAT 1024 vars ratio 5.2, coloring 1000 vertices, subset n=36) and a test
RSA-2048 modulus for the VDF (small T for correctness, then T=4,000,000
for timing). Prints timings + verification results as JSON lines.
Run: .venv/bin/python test_solvers.py [--skip-vdf-full]
"""
import json
import random
import sys
import time

import gmpy2

sys.path.insert(0, __file__.rsplit('/', 1)[0])
from solvers import (solve_coloring, solve_sat, solve_subset, vdf_compute,
                     vdf_verify)


def log(**kw):
    print(json.dumps(kw), flush=True)


def check_sat(n, clauses, ans):
    assert len(ans) == n and set(ans) <= {'0', '1'}
    for c in clauses:
        assert any((lit > 0) == (ans[abs(lit) - 1] == '1') for lit in c), c
    return True


def check_coloring(n, edges, ans):
    assert len(ans) == n and set(ans) <= {'0', '1', '2'}
    for u, v in edges:
        assert ans[u] != ans[v], (u, v)
    return True


def check_subset(numbers, target, ans):
    assert len(ans) == len(numbers) and set(ans) <= {'0', '1'}
    assert sum(int(n) for n, b in zip(numbers, ans) if b == '1') == int(target)
    return True


def gen_sat(n=1024, ratio=5.2, seed=1):
    rng = random.Random(seed)
    planted = [rng.randint(0, 1) for _ in range(n)]
    m = int(n * ratio)
    clauses = []
    for _ in range(m):
        vs = rng.sample(range(1, n + 1), 3)
        lits = [v if rng.random() < 0.5 else -v for v in vs]
        # force at least one true literal under the planted assignment
        if not any((lit > 0) == bool(planted[abs(lit) - 1]) for lit in lits):
            i = rng.randrange(3)
            v = abs(lits[i])
            lits[i] = v if planted[v - 1] else -v
        clauses.append(lits)
    return clauses


def gen_coloring(n=1000, avg_deg=5.6, seed=2):
    rng = random.Random(seed)
    color = [rng.randrange(3) for _ in range(n)]
    m = int(n * avg_deg / 2)
    edges, seen = [], set()
    while len(edges) < m:
        u, v = rng.randrange(n), rng.randrange(n)
        if u == v or color[u] == color[v]:
            continue
        key = (min(u, v), max(u, v))
        if key in seen:
            continue
        seen.add(key)
        edges.append([u, v])
    return edges


def gen_subset(n=36, seed=3):
    rng = random.Random(seed)
    numbers = [rng.randint(10**9, 10**12) for _ in range(n)]
    chosen = [rng.random() < 0.5 for _ in range(n)]
    target = sum(v for v, c in zip(numbers, chosen) if c)
    return [str(v) for v in numbers], str(target)


def gen_rsa(bits=1024, seed=4):
    rng = random.Random(seed)
    def prime():
        while True:
            c = gmpy2.mpz(rng.getrandbits(bits) | (1 << (bits - 1)) | 1)
            p = gmpy2.next_prime(c)
            if p.bit_length() == bits:
                return int(p)
    return prime() * prime()


def main():
    skip_full = '--skip-vdf-full' in sys.argv
    t0 = time.time()
    clauses = gen_sat()
    t = time.time()
    ans = solve_sat(1024, clauses)
    log(test='sat', n=1024, clauses=len(clauses), seconds=round(time.time() - t, 2),
        valid=check_sat(1024, clauses, ans))
    edges = gen_coloring()
    t = time.time()
    ans = solve_coloring(1000, edges)
    log(test='coloring', n=1000, edges=len(edges), seconds=round(time.time() - t, 2),
        valid=check_coloring(1000, edges, ans))
    numbers, target = gen_subset()
    t = time.time()
    ans = solve_subset(numbers, target)
    log(test='subset', n=36, seconds=round(time.time() - t, 3),
        valid=check_subset(numbers, target, ans))
    N = gen_rsa()
    x = random.Random(5).randrange(2, N - 1)
    T_small = 1000
    t = time.time()
    y, proof, _l, tm = vdf_compute(x, T_small, N)
    log(test='vdf_small', T=T_small, seconds=round(time.time() - t, 2),
        timings={k: round(v, 2) for k, v in tm.items()},
        valid=vdf_verify(x, y, proof, T_small, N))
    if not skip_full:
        t = time.time()
        y, proof, _l, tm = vdf_compute(x, 4_000_000, N)
        log(test='vdf_tier1', T=4_000_000, seconds=round(time.time() - t, 2),
            timings={k: round(v, 2) for k, v in tm.items()},
            valid=vdf_verify(x, y, proof, 4_000_000, N))
    log(total_s=round(time.time() - t0, 2), done=True)


if __name__ == '__main__':
    main()
