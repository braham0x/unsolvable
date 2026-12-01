"""Degree-sensitivity probe for the coloring solver: same planted generator,
varying average degree. Also tries Glucose4 on the 5.6 instance."""
import sys
import time

sys.path.insert(0, '/home/hatch/workspace/unsolvable')
from test_solvers import gen_coloring, check_coloring


def main():
    for deg in (3.0, 4.0, 4.7, 5.6):
        edges = gen_coloring(n=1000, avg_deg=deg, seed=2)
        from solvers import solve_coloring
        t = time.time()
        try:
            ans = solve_coloring(1000, edges, timeout=60)
            print(f"deg={deg} SOLVED {time.time()-t:.1f}s "
                  f"valid={check_coloring(1000, edges, ans)}", flush=True)
        except Exception as e:
            print(f"deg={deg} FAILED after {time.time()-t:.1f}s: {e}",
                  flush=True)


if __name__ == '__main__':
    main()
