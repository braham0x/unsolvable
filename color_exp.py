"""Experiment: DSATUR with least-constraining-value ordering + random
restarts on the planted 1000-vertex / avg-degree-5.6 coloring instance."""
import random
import sys
import time

sys.path.insert(0, '/home/hatch/workspace/unsolvable')
from test_solvers import gen_coloring


def dsatur(vertices, edges, colors=3, max_steps=200000, seed=0):
    rng = random.Random(seed)
    adj = [[] for _ in range(vertices)]
    for u, v in edges:
        adj[u].append(v)
        adj[v].append(u)
    color = [-1] * vertices
    domain = [(1 << colors) - 1] * vertices
    steps = [0]

    def select():
        best, best_sat, best_deg = -1, -1, -1
        for v in range(vertices):
            if color[v] != -1:
                continue
            sat = len({color[u] for u in adj[v] if color[u] != -1})
            deg = sum(1 for u in adj[v] if color[u] == -1)
            if sat > best_sat or (sat == best_sat and deg > best_deg):
                best, best_sat, best_deg = v, sat, deg
        return best

    def dfs(colored):
        steps[0] += 1
        if steps[0] > max_steps:
            raise TimeoutError
        if colored == vertices:
            return True
        v = select()
        cand = []
        for c in range(colors):
            if not (domain[v] >> c) & 1:
                continue
            cost = sum(1 for u in adj[v]
                       if color[u] == -1 and (domain[u] >> c) & 1)
            cand.append((cost + rng.random() * 0.5, c))
        cand.sort()
        for _, c in cand:
            color[v] = c
            removed = []
            ok = True
            for u in adj[v]:
                if color[u] == -1 and (domain[u] >> c) & 1:
                    domain[u] &= ~(1 << c)
                    removed.append(u)
                    if domain[u] == 0:
                        ok = False
                        break
            if ok and dfs(colored + 1):
                return True
            for u in removed:
                domain[u] |= (1 << c)
            color[v] = -1
        return False

    try:
        if dfs(0):
            return ''.join(str(c) for c in color), steps[0]
    except TimeoutError:
        return None, steps[0]
    return None, steps[0]


if __name__ == '__main__':
    edges = gen_coloring()
    t0 = time.time()
    for attempt in range(30):
        ans, steps = dsatur(1000, edges, seed=attempt)
        if ans:
            ok = all(ans[u] != ans[v] for u, v in edges)
            print(f"SOLVED restart={attempt} steps={steps} "
                  f"time={time.time() - t0:.2f}s valid={ok}", flush=True)
            break
        print(f"restart {attempt}: budget exhausted steps={steps} "
              f"t={time.time() - t0:.1f}s", flush=True)
    else:
        print("FAILED all restarts", flush=True)
