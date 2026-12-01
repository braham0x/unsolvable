"""Experiment: min-conflicts local search for planted 3-colouring."""
import random
import sys
import time

sys.path.insert(0, '/home/hatch/workspace/unsolvable')
from test_solvers import gen_coloring


def min_conflicts(vertices, edges, colors=3, max_flips=300000, noise=0.05,
                  seed=0):
    rng = random.Random(seed)
    adj = [[] for _ in range(vertices)]
    for u, v in edges:
        adj[u].append(v)
        adj[v].append(u)
    color = [rng.randrange(colors) for _ in range(vertices)]
    # conflict count per vertex
    conf = [0] * vertices
    for u, v in edges:
        if color[u] == color[v]:
            conf[u] += 1
            conf[v] += 1
    total_bad = sum(1 for u, v in edges if color[u] == color[v])
    for flip in range(max_flips):
        if total_bad == 0:
            return ''.join(str(c) for c in color), flip
        # pick a random conflicted vertex
        v = rng.randrange(vertices)
        tries = 0
        while conf[v] == 0 and tries < 50:
            v = rng.randrange(vertices)
            tries += 1
        if conf[v] == 0:
            v = next((i for i in range(vertices) if conf[i] > 0), None)
            if v is None:
                return ''.join(str(c) for c in color), flip
        if rng.random() < noise:
            new_c = rng.randrange(colors)
        else:
            best, best_cost = None, None
            for c in range(colors):
                if c == color[v]:
                    continue
                cost = sum(1 for u in adj[v] if color[u] == c)
                if best_cost is None or cost < best_cost:
                    best, best_cost = c, cost
            new_c = best if best is not None else color[v]
        if new_c != color[v]:
            old = color[v]
            for u in adj[v]:
                if color[u] == old:
                    conf[v] -= 1
                    conf[u] -= 1
                    total_bad -= 1
                if color[u] == new_c:
                    conf[v] += 1
                    conf[u] += 1
                    total_bad += 1
            color[v] = new_c
    return None, max_flips


if __name__ == '__main__':
    edges = gen_coloring()
    t0 = time.time()
    for attempt in range(20):
        ans, flips = min_conflicts(1000, edges, seed=attempt)
        if ans:
            ok = all(ans[u] != ans[v] for u, v in edges)
            print(f"SOLVED restart={attempt} flips={flips} "
                  f"time={time.time() - t0:.2f}s valid={ok}", flush=True)
            break
        print(f"restart {attempt}: no solve flips={flips} "
              f"t={time.time() - t0:.1f}s", flush=True)
    else:
        print("FAILED all restarts", flush=True)
