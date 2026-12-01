"""UNSOLVABLE puzzle solvers — Tier I sizes (SAT 1024 vars, coloring 1000
vertices, subset n=36, VDF T=4,000,000). All solvers are pure functions:
puzzle payload in, answer string out. No network, no wallet, no signing.
"""
import hashlib
import time

# ---------------------------------------------------------------- SAT ----
def solve_sat(variables, clauses, timeout=120):
    """3-SAT via PySAT (Cadical, fallback Glucose). clauses: list of lists of
    signed 1-indexed literals. Returns '0'/'1' string of length `variables`."""
    from pysat.solvers import Cadical153, Glucose4
    solver = None
    last_err = None
    for cls in (Cadical153, Glucose4):
        try:
            solver = cls(bootstrap_with=[list(map(int, c)) for c in clauses])
            break
        except Exception as e:  # pragma: no cover - solver missing
            last_err = e
    if solver is None:
        raise RuntimeError(f"no SAT solver available: {last_err}")
    with solver:
        ok = solver.solve()
        if not ok:
            raise ValueError("SAT instance unsatisfiable (should not happen: "
                             "server generates with a hidden solution)")
        model = solver.get_model()
    assign = ['0'] * variables
    for lit in model:
        v = abs(lit)
        if 1 <= v <= variables:
            assign[v - 1] = '1' if lit > 0 else '0'
    return ''.join(assign)


# ------------------------------------------------------------ COLORING ----
def _sat_coloring_worker(vertices, edges, colors, solver_name, queue):
    """Runs in a child process: SAT-reduction colouring with symmetry
    breaking (vertex 0 fixed to colour 0, one of its neighbours to 1).
    Result ('ok', answer) or ('error', reason) on queue."""
    from pysat.solvers import Cadical153, Glucose4, Kissat404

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
    cls = {'kissat': Kissat404, 'cadical': Cadical153,
           'glucose': Glucose4}.get(solver_name, Cadical153)
    try:
        solver = cls(bootstrap_with=clauses)
    except Exception as e:
        queue.put(("error", f"solver {solver_name} unavailable: {e}"))
        return
    with solver:
        if not solver.solve():
            queue.put(("error", "unsatisfiable"))
            return
        model = set(solver.get_model())
    out = []
    for v in range(vertices):
        col = next(c for c in range(colors) if var(v, c) in model)
        out.append(str(col))
    queue.put(("ok", ''.join(out)))


def solve_coloring(vertices, edges, colors=3, timeout=240):
    """3-colouring. Phase 1: incremental DSATUR + forward checking + LCV,
    randomized restarts (up to ~half the budget). Phase 2: SAT reduction
    (Cadical) in a child process with a hard wall-clock cap. Returns
    '0'/'1'/'2' string of length `vertices`.
    Timeout raised 120 -> 240 s on 2026-11-15: the first live colouring
    stage (window 2077205) took 84.49 s, leaving thin margin under the
    old cap; worst case SAT 12 s + colouring 240 s + VDF 30 s still fits
    the 480 s attempt clock (guard at 450 s)."""
    import multiprocessing as mp
    import random
    import sys
    sys.setrecursionlimit(100000)
    adj = [[] for _ in range(vertices)]
    for (u, v) in edges:
        adj[u].append(v)
        adj[v].append(u)

    def dsatur_once(seed, max_steps):
        rng = random.Random(seed)
        color = [-1] * vertices
        domain = [(1 << colors) - 1] * vertices
        sat_mask = [0] * vertices
        sat_count = [0] * vertices
        uncolored_deg = [len(adj[v]) for v in range(vertices)]
        steps = [0]

        def select():
            best, best_key = -1, None
            for v in range(vertices):
                if color[v] != -1:
                    continue
                key = (sat_count[v], uncolored_deg[v])
                if best_key is None or key > best_key:
                    best, best_key = v, key
            return best

        def dfs(colored):
            steps[0] += 1
            if steps[0] > max_steps:
                raise TimeoutError("step budget")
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
                undo = []
                ok = True
                for u in adj[v]:
                    if color[u] != -1:
                        continue
                    uncolored_deg[u] -= 1
                    undo.append(('deg', u))
                    if not (sat_mask[u] >> c) & 1:
                        sat_mask[u] |= (1 << c)
                        sat_count[u] += 1
                        undo.append(('sat', u))
                    if (domain[u] >> c) & 1:
                        domain[u] &= ~(1 << c)
                        undo.append(('dom', u))
                        if domain[u] == 0:
                            ok = False
                            break
                if ok and dfs(colored + 1):
                    return True
                for kind, u in reversed(undo):
                    if kind == 'deg':
                        uncolored_deg[u] += 1
                    elif kind == 'sat':
                        sat_mask[u] &= ~(1 << c)
                        sat_count[u] -= 1
                    else:
                        domain[u] |= (1 << c)
                color[v] = -1
            return False

        try:
            if dfs(0):
                return ''.join(str(c) for c in color)
        except TimeoutError:
            return None
        return None

    t_end = time.time() + timeout
    dsatur_end = time.time() + timeout * 0.5
    attempt = 0
    while time.time() < dsatur_end:
        ans = dsatur_once(1000 + attempt, 300000)
        if ans:
            return ans
        attempt += 1
    # Phase 2: race Kissat vs Cadical in child processes, hard-capped.
    remaining = max(5, t_end - time.time())
    ctx = mp.get_context("fork")
    queue = ctx.Queue()
    procs = []
    for name in ("kissat", "cadical"):
        p = ctx.Process(target=_sat_coloring_worker,
                        args=(vertices, edges, colors, name, queue))
        p.start()
        procs.append(p)
    status, payload = None, None
    try:
        status, payload = queue.get(timeout=remaining)
    except Exception:
        status, payload = "error", "SAT race timed out"
    finally:
        for p in procs:
            if p.is_alive():
                p.terminate()
            p.join(timeout=5)
    if status != "ok":
        raise ValueError(f"colouring failed: {payload}")
    return payload



def solve_subset(numbers, target):
    """Meet-in-the-middle subset-sum. numbers/target: ints (or decimal
    strings). Returns '0'/'1' string, one char per number."""
    nums = [int(n) for n in numbers]
    tgt = int(target)
    n = len(nums)
    half = n // 2
    left, right = nums[:half], nums[half:]

    left_sums = {}
    for mask in range(1 << len(left)):
        s = 0
        for i in range(len(left)):
            if mask >> i & 1:
                s += left[i]
        if s not in left_sums:
            left_sums[s] = mask
    for mask in range(1 << len(right)):
        s = 0
        for i in range(len(right)):
            if mask >> i & 1:
                s += right[i]
        need = tgt - s
        if need in left_sums:
            lm = left_sums[need]
            ans = ['0'] * n
            for i in range(len(left)):
                if lm >> i & 1:
                    ans[i] = '1'
            for i in range(len(right)):
                if mask >> i & 1:
                    ans[half + i] = '1'
            return ''.join(ans)
    raise ValueError("no subset sums to target")


# ----------------------------------------------------------------- VDF ----
def hash_to_prime(x, y, T):
    """l = hashToPrime(x, y, T) per docs: s = sha256('unsolvable-vdf|' +
    hex(x) + '|' + hex(y) + '|' + T); first 16 bytes big-endian, set bit 127
    and bit 0, add 2 until prime. hex() = lowercase, no 0x, no leading 0s."""
    import gmpy2
    hx, hy = format(int(x), 'x'), format(int(y), 'x')
    s = hashlib.sha256(f"unsolvable-vdf|{hx}|{hy}|{int(T)}".encode()).digest()
    l = int.from_bytes(s[:16], 'big')
    l |= (1 << 127) | 1
    while not gmpy2.is_prime(l):
        l += 2
    return l


def vdf_compute(x, T, N, use_gmpy2=True):
    """Sequential squarings y = x^(2^T) mod N, plus Wesolowski proof.
    Returns (y, proof, l, timings dict). Timings: squaring seconds, proof
    seconds. Proof verified by vdf_verify()."""
    import gmpy2
    x, N, T = int(x), int(N), int(T)
    t0 = time.time()
    if use_gmpy2:
        y = gmpy2.mpz(x)
        Nm = gmpy2.mpz(N)
        for _ in range(T):
            y = (y * y) % Nm
        y = int(y)
    else:  # pure-python fallback
        y = x
        for _ in range(T):
            y = (y * y) % N
    t_sq = time.time() - t0
    l = hash_to_prime(x, y, T)
    t1 = time.time()
    e = (1 << T) // l
    if use_gmpy2:
        proof = int(gmpy2.powmod(gmpy2.mpz(x), gmpy2.mpz(e), gmpy2.mpz(N)))
    else:
        proof = pow(x, e, N)
    t_proof = time.time() - t1
    return y, proof, l, {'squaring_s': t_sq, 'proof_s': t_proof}


def vdf_verify(x, y, proof, T, N):
    """Server check: proof^l * x^(2^T mod l) == y (mod N)."""
    l = hash_to_prime(x, y, T)
    lhs = (pow(proof, l, N) * pow(x, pow(2, T, l), N)) % N
    return lhs == (int(y) % int(N))


def solve_puzzle(puzzle):
    """Dispatch on the server puzzle shape. puzzle is the stage payload dict
    (or {'type':..., 'payload': {...}}). Returns the answer string, except
    stage 3 which returns (y, proof) hex strings — handled by solve_vdf_stage.
    """
    ptype = puzzle.get('type') or puzzle.get('puzzleType')
    payload = puzzle.get('payload', puzzle)
    if ptype == 'sat':
        return solve_sat(int(payload['variables']), payload['clauses'])
    if ptype == 'coloring':
        return solve_coloring(int(payload['vertices']), payload['edges'],
                              int(payload.get('colors', 3)))
    if ptype == 'subset':
        return solve_subset(payload['numbers'], payload['target'])
    raise ValueError(f"unknown puzzle type: {ptype!r}")


def solve_vdf_stage(payload):
    """Stage-3 payload: {modulus, x, T} (hex strings or ints). Returns
    {'y': '0x..', 'proof': '0x..'} ready to submit."""
    N = int(payload['modulus'], 16) if isinstance(payload['modulus'], str) else int(payload['modulus'])
    x = int(payload['x'], 16) if isinstance(payload['x'], str) else int(payload['x'])
    T = int(payload['T'])
    y, proof, _l, timings = vdf_compute(x, T, N)
    assert vdf_verify(x, y, proof, T, N), "VDF self-verification failed"
    return {'y': '0x' + format(y, 'x'), 'proof': '0x' + format(proof, 'x')}, timings
