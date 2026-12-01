"""Try Kissat / MapleChrono / CryptoMinisat + symbreak on 4.7-degree."""
import multiprocessing as mp
import sys
import time

sys.path.insert(0, '/home/hatch/workspace/unsolvable')
from test_solvers import gen_coloring, check_coloring


def sat_worker(vertices, edges, colors, solver_name, queue):
    from pysat.solvers import Kissat404, MapleChrono, CryptoMinisat

    def var(v, c):
        return v * colors + c + 1

    clauses = []
    for v in range(vertices):
        clauses.append([var(v, c) for c in range(colors)])
        for c1 in range(colors):
            for c2 in range(c1 + 1, colors):
                clauses.append([-var(v, c1), -var(v, c2)])
    for (u, v) in edges:
        for c in range(colors):
            clauses.append([-var(u, c), -var(v, c)])
    adj0 = [v for (u, v) in edges if u == 0] + [u for (u, v) in edges if v == 0]
    clauses.append([var(0, 0)])
    if adj0:
        clauses.append([var(adj0[0], 1)])
    cls = {'kissat': Kissat404, 'maplechrono': MapleChrono,
           'cryptominisat': CryptoMinisat}[solver_name]
    with cls(bootstrap_with=clauses) as s:
        ok = s.solve()
        if not ok:
            queue.put(('unsat', None))
            return
        model = set(s.get_model())
    out = []
    for v in range(vertices):
        col = next(c for c in range(colors) if var(v, c) in model)
        out.append(str(col))
    queue.put(('ok', ''.join(out)))


def run_solver(name, vertices, edges, colors, budget):
    ctx = mp.get_context('fork')
    q = ctx.Queue()
    p = ctx.Process(target=sat_worker, args=(vertices, edges, colors, name, q))
    t = time.time()
    p.start()
    try:
        status, ans = q.get(timeout=budget)
        dt = time.time() - t
        p.join(timeout=5)
        if status == 'ok':
            print(f"{name}+symbreak SOLVED {dt:.1f}s "
                  f"valid={check_coloring(vertices, edges, ans)}", flush=True)
        else:
            print(f"{name}+symbreak UNSAT {dt:.1f}s", flush=True)
    except Exception:
        p.terminate()
        print(f"{name}+symbreak TIMEOUT after {budget}s", flush=True)
    finally:
        if p.is_alive():
            p.terminate()
        p.join(timeout=5)


if __name__ == '__main__':
    edges = gen_coloring(n=1000, avg_deg=4.7, seed=2)
    for name in ('kissat', 'maplechrono', 'cryptominisat'):
        run_solver(name, 1000, edges, 3, 120)
