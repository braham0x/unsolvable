# UNSOLVABLE — Build Report

Built 2026-11-14 ~16:05–17:00 WAT. Preparation + live watcher. No BNB spent,
no real attempt started, no transaction executed, nothing signed.

## What was built (in `~/workspace/unsolvable/`)

| File | Purpose |
|---|---|
| `config.json` | `AUTO_MINT=true` (Braham's choice, 2026-11-14 16:07 WAT), wallet `0xfd7703…e16B`, agentId, NFT `0x9e95Da84…70904`, signer, endpoints |
| `solvers.py` | SAT (PySAT Cadical/Glucose), colouring (incremental DSATUR + SAT race), subset-sum MITM, Wesolowski VDF (gmpy2) |
| `client.py` | API client (`/api/window`, `/api/info`, auth challenge/verify, attempt, answer) + baw EIP-712 login helper |
| `mint.py` | `mint(permit, signature)` ABI encoding, baw preview verification, execute, receipt + on-chain ownership check |
| `runner.py` | `--monitor` poll loop, `--once` single poll, `--self-test` full mock attempt |
| `start_watcher.sh` / `stop_watcher.sh` | Start/stop the monitor-mode watcher (nohup, pid file) |
| `state.json` | Durable state: last poll, last window, attempted windows, permit, mint |
| `logs/` | Per-day JSON-line run logs + `watcher.out` |
| `.venv/` | Python 3.12 venv: `python-sat 1.9.dev22`, `gmpy2 2.3.2`, `pycryptodome` |

## Measured solver timings (Tier I sizes, 4-core VM)

| Puzzle | Instance | Time | Verified |
|---|---|---|---|
| SAT | 1024 vars, 5324 clauses (ratio 5.2, planted) | **11.6 s** (Cadical) | answer checked clause-by-clause |
| Subset-sum | n=36 | **0.88 s** (meet-in-the-middle) | sum == target |
| VDF | T=1,000 (correctness) | 0.01 s | `proof^l * x^(2^T mod l) == y (mod N)` holds |
| VDF | T=4,000,000 (Tier I) | **30.0 s** (squaring 16.3 s + proof 13.7 s, gmpy2) | verification equation holds |
| Colouring | 1000 vertices, avg degree 3.0 | 0.1 s | valid |
| Colouring | 1000 vertices, avg degree 4.0 | 0.3 s | valid |
| Colouring | 1000 vertices, avg degree 4.7 | **FAIL** — unsolved in 60 s | see below |
| Colouring | 1000 vertices, avg degree 5.6 | **FAIL** — unsolved in 60 s | see below |

Full attempt budget: 8 min. Worst case with measured solvers (SAT 12 s +
VDF 30 s + overhead) ≈ 1 min — comfortable. A colouring stage at low degree
adds <1 s.

## Colouring limitation — read this

Planted 3-colouring instances hit the phase-transition cliff at average
degree ≈4.69. My test instances at degree 4.7 and 5.6 were **not solved** by
any of these within 60–120 s each, all with symmetry breaking
(vertex 0 → colour 0, a neighbour → colour 1):

- DSATUR (incremental saturation, forward checking, least-constraining-value
  ordering, randomized restarts)
- SAT reduction via Cadical, Glucose4, Kissat404, MapleChrono, CryptoMinisat

Degrees ≤4.0 solve in under a second. The server's real Tier I colouring
degree is **unknown** (the docs only publish vertex counts; avg degree 5.6 is
stated only for FINAL 333). If a live colouring stage is at degree ≥4.7, the
attempt will likely fail that stage and cost the 15-minute cooldown. The
runner caps colouring at 120 s (DSATUR ~60 s, then a Kissat-vs-Cadical race)
so a hard instance cannot eat the whole 8-minute clock; it fails fast and
keeps polling for the next window. Improving this would need a different
approach (e.g. belief-propagation/spectral planted-partition recovery) —
not built, flagged here rather than hidden.

## End-to-end self-test — PASSED

`runner.py --self-test` ran the whole flow against a local mock server
(generated SAT + subset + small-VDF stages, fake permit): login → stage 1 →
stage 2 → stage 3 → permit → mint calldata built and structurally validated
(516 bytes, selector `0x739cd98c`, minter bytes in place).

## Mint calldata — verified against the real contract

Fetched the NFT ABI from Sourcify v2. `mint(tuple p, bytes sig)` components
are exactly minter, agentId, windowId, difficulty, puzzleType, solveTime,
attempts, solutionHash, deadline, nonce — matching `mint.py` field order.
`tokenOfAgent(uint256)` / `ownerOf(uint256)` confirmed present for the
post-mint ownership check. Preview verification requires: target == NFT
contract, value 0, minter == wallet, no simulation error, no authority or
allowance changes, no ERC20 movement, no risk flags. Anything else → STOP,
no execute.

## What is still untested (deliberately)

- **Live login / attempt flow.** Never started a real attempt, per the build
  rules (a failed attempt costs a 15-min cooldown and windows are scarce).
  The client parses stage responses tolerantly and logs raw responses, but
  the exact live JSON shapes for stage transitions and the permit response
  are inferred from the docs, not observed. First live window is the real
  test; the runner logs everything to `logs/` for diagnosis.
- **Live mint preview/execute.** Only the mock path ran. The preview gate
  above is the safety net.
- **Lottery.** 30% win chance per completed attempt; a loss also costs the
  15-min cooldown.

## Watcher status

Started in monitor mode (`start_watcher.sh`, nohup, pid in `watcher.pid`).
Polls `GET /api/window` every 30 s. On an open window with slots it runs the
full attempt flow and, on a lottery win, mints immediately (AUTO_MINT=true)
after the internal preview check, then verifies receipt + ownership and
logs token id / txHash / gas. Last live poll before start: window closed,
52 minted, Tier I.

## Risks / blockers

- **Wallet session expires 2026-11-14 21:06 WAT.** The watcher checks
  `baw wallet status` before any attempt; after expiry it will log
  "wallet_not_connected" and skip attempts (polling continues). A fresh
  login is needed for windows after that — the watcher cannot log in by
  itself (needs Braham's QR scan).
- Dev Mode is on until 2026-11-20 — fine.
- Permit lives 5 minutes; the mint path is built to execute immediately
  after the preview check.
- Colouring hardness above (degree ≥4.7) is the main technical risk.

## First live window — 2026-11-15 04:00–04:15 WAT (id 2077200) — MISSED
- Window opened during a watcher-down gap (watcher died ~03:39 WAT, watchdog restarted it 04:05 WAT). Minted 52 -> 85.
- BUG 1 (fixed live): monitor_loop gated attempts on `w["slotsLeft"]`, which the real /api/window never returns (only MockApi had it). Real payload: `window.remaining` (52). Watcher polled open=true for 2 min without attempting. Fix: fall back to `window.remaining`; windowId falls back to `window.id`.
- Attempts after the fix: #1 login IncompleteRead; #2/#3 died exactly 25s after login_ok (client `_req` timeout=25s, server slow under window load); #4 IncompleteRead in 3s. Window closed 04:15 WAT, minted 85. No permit, no mint, no BNB spent.
- FIX 2 (fixed live): client.py `_req` timeout 25 -> 120s, plus 3-tries retry (2s/5s backoff) on transient network failures only (IncompleteRead/TimeoutError/ConnectionError/URLError); HTTPError responses never retried.
- FIX 3: start_watcher.sh now `pkill -f "runner.py --monitor"` first — two monitor processes (2285, 2515) were found alive at once. NOTE: never run pkill -f from an exec shell whose own command line contains the pattern — it kills itself; use exact PIDs there.
- No stage answer was ever submitted, so no 15-min cooldown was incurred; the next window is a clean shot. Watcher pid 2850 live from 04:17 WAT, polling closed window.
- Lesson: the mock's window shape drifted from the live API. Any future change to /api/window parsing must be checked against a live poll, not the mock.

## Second live window — 2026-11-15 09:59-10:14 WAT (id 2077201) — MISSED
- Watcher caught it immediately (first poll 09:59:05Z open, attempt_start at once) — the slotsLeft fix worked. Minted 85 -> 121.
- start_attempt response lost (server dropped the connection under window load). The _req retry re-POSTed -> HTTP 409 ATTEMPT_ACTIVE, attempt 9e43b0de2f36d513469cdcc3 (startedAt 1794733150 = 08:59:10Z, deadline 1794733630). Verified live via GET /api/attempt/{id}: status TIMEOUT, stage 1, NO puzzle in the response — the puzzle exists only in the start_attempt response. The stranded attempt's 8-min expiry triggers a 15-min cooldown (docs), so the window was unrecoverable. MCP /api/mcp is 403 from this client (even with initialize); REST is the working path.
- FIXES (2026-11-15 ~11:00 WAT, all verified):
  1. _req takes retries param; state-changing POSTs (start_attempt, submit_answer, auth_verify) use retries=0 — a re-POST after a lost response can only 409 or double-submit. GETs + auth_challenge keep retries.
  2. HTTPError code normalization: payload {"error": {...dict...}} now yields the inner code string (was the whole dict).
  3. run_attempt returns (permit, outcome, info); outcome permit/failed/transient. Monitor marks a window attempted ONLY on a definitive failure; transient pre-attempt failures retry (max 3/window). Also skips starting an attempt with <3 min of window left (closesAt check).
  4. On ATTEMPT_ACTIVE: resume via GET /api/attempt/{id}; if it carries a stage puzzle, continue solving from that stage; else log stranded_no_puzzle and fail the window cleanly.
  5. LATENT BUG: stage-3 submit sent y/proof nested under "answer". Docs + MCP schema require y/proof as top-level fields. submit_answer now merges y/proof at top level. The mock never caught this (it ignores the body) — a live stage-3 submit would have failed.
  6. Single explicit re-submit of a lost stage answer (same stage/answer); WRONG_STAGE on re-submit -> stranded/failed.
- Verification: self-test PASSED under .venv (mock SAT->subset->VDF->permit->calldata). Resume mock tests: puzzle-resume -> permit won; status-only -> failed/stranded_no_puzzle. Watcher restarted with the fixed code (pid 2924, 11:07 WAT), single process, polling, minted 121.
- Residual risk, stated plainly: if a start_attempt (or submit) response is lost, the attempt is stranded — the API offers no puzzle-fetch. Mitigation is only connection robustness (120s timeout, GET retries) + clean failure handling. The next live window is the real test of the resume path.

## Third live window — 2026-11-15 11:43-11:58 WAT (id 2077202) — MISSED
- Sequence (UTC): 10:43:10 login_ok, start_attempt response lost (NETWORK) -> transient n=1; 10:43:45 same -> transient n=2; 10:44:27 third try -> 409 ATTEMPT_ACTIVE, attempt e3c2eef0607636fdcc059d18 (deadline 10:51:11Z, i.e. try 1's POST had created it); resume GET failed NETWORK IncompleteRead(7618 bytes read) after retries -> stranded_no_puzzle -> attempt_failed. Minted 122 -> 155. No mint, no BNB spent. Cooldown from the stranded attempt's expiry ran to ~11:06:11Z, so no recovery within the window was possible.
- Why the ~11:00 fix did not prevent it: the _req no-retry rule removed the in-request re-POST, but the monitor-level transient retry re-runs the whole attempt (fresh login + start_attempt) — the same re-POST one level up. The 409 is not the problem; it is how the attemptId is LEARNED after a lost response. The failure is in the resume step.
- Key observation: the resume GET read 7618 bytes before the connection cut — the response for an ACTIVE attempt is large, consistent with it CARRYING THE STAGE PUZZLE. So the resume path is probably real; it just needs to survive the drops.
- FIXES (2026-11-15 ~11:55 WAT):
  1. get_attempt now retries=4 (5 tries), timeout=180s — the resume GET is the only recovery path, so it gets the most retries.
  2. Monitor waits 90s after first seeing a window open before attempting (unless <=10 slots left) — all three lost windows failed inside the first ~90s, the opening load spike.
  3. SELF-INFLICTED STATE WIPE FOUND + FIXED: the self-test and /tmp/test_resume.py called run_attempt, which save_state()s to the REAL state.json — my 11:53 WAT verification run overwrote it with {"attempted_windows": [], "current_attempt": "mock-2"}. The restarted watcher then treated 2077202 as unattempted. Restored attempted_windows to [2077200, 2077201, 2077202] by hand and restarted the watcher (pid 9324). self_test() now uses a temp state file (STATE_FILE monkeypatched) — verified: self-test passes and the real state is untouched afterwards.
- Residual risk: if a start_attempt response is lost AND the resume GET cannot get through in ~5 tries, the window is still lost. The next live window is the real test of the resume path + the 90s delay.

## Windows 2077203 (13:06 WAT) and 2077204 (15:30 WAT) — ATTEMPTED, both failed on the SUBMIT step
- 2077203: 90s wait worked (waited 0/30/61s, slots 80->63). start_attempt response lost -> transient n=1; retry -> 409 ATTEMPT_ACTIVE (77886167fd59caef17e3c485); resume GET WORKED — attempt_resumed stage 1 (first time the resume path has returned a puzzle live). Stage 1 (subset) solved in 0.41s. Submit response lost (NETWORK) -> re-submit -> WRONG_STAGE "expected stage 2" -> code gave up (submit_lost). The answer HAD been accepted; only its response was lost.
- 2077204: start_attempt worked first try (0c4bbb8645f7a60704699df1). Stage 1 (subset) solved in 0.56s. Same submit failure: response lost -> re-submit WRONG_STAGE -> submit_lost.
- ROOT CAUSE (code, not server): on a WRONG_STAGE re-submit the code returned failed instead of resuming from the advanced stage via get_attempt (which we now KNOW returns the puzzle for ACTIVE attempts).
- FIX (2026-11-15 ~16:05 WAT): in _solve_stages, a WRONG_STAGE on the submit re-submit now calls resume_attempt and CONTINUES the stage loop from the returned stage/puzzle; only if no puzzle comes back does it fail (submit_lost). Verified with a mock (lost stage-1 response + WRONG_STAGE + get_attempt stage-2 puzzle -> full permit). Self-test PASSED. Watcher restarted with fixed code (pid 2544, 16:06 WAT), polling, minted 259.
- Watchdog restarted the watcher once in this period (15:59 WAT: pid 1852 dead, last poll 15:56 WAT; new pid 2143, verified alive). Watcher deaths are VM restarts; the 5-min watchdog keeps covering them.
- Score so far: 5 windows seen, 5 lost (2077200, 2077201, 2077202, 2077203, 2077204). Each fix has moved the failure one step further into the attempt (start -> resume -> submit). The submit-resume fix is the last known gap in the attempt flow; the next live window is the test.

## Window 2077205 (16:39-16:54 WAT) — ATTEMPTED, closest yet, failed at stage 3 (VDF puzzle unrecoverable)
- 90s wait, then attempt_start 15:41:00Z, login_ok, attempt_started 42dfd12ffbbbaf435047c261 (deadline 15:49:07Z). Stage 1 (subset) solved 0.51s. Submit response lost -> re-submit WRONG_STAGE -> NEW FIX WORKED LIVE: submit_resumed_after_wrong_stage, stage 2 (first live validation of the WRONG_STAGE resume).
- Stage 2 was COLORING — solved in 84.49s (first live colouring solve; under the 120s cap, but close). Stage-2 submit response lost -> re-submit WRONG_STAGE "expected stage 3" -> resume_attempt called, get_attempt returned ACTIVE stage 3 but NO puzzle -> submit_lost, attempt_failed 15:42:46Z.
- VERIFIED LIVE (manual probe, attempt still ACTIVE): GET /api/attempt/{id} for a stage-3 attempt returns bare status only {attemptId, status, stage: 3, difficultyTier, windowId, startedAt, deadline} — no modulus/x/T. The VDF parameters live ONLY in the stage-2 submit response. A lost stage-2 response strands the attempt at stage 3 with no recovery path (MCP attempt_status is 403 from this client; no other endpoint returns VDF params).
- Pattern now clear: POST (submit) responses drop far more often than GETs under window load (4 lost submit responses across 2077203/2077204/2077205 vs polls almost always OK). Stage-1 loss is recoverable (resume returns the puzzle); stage-2 loss is fatal.
- CHANGES 2026-11-15 ~16:47 WAT (user: "Do everything possible to not miss the next unsolvable mint"):
  1. Watchdog cron tightened 5 min -> 2 min (next run 16:48 WAT) — longest watcher-down gap now ~2 min + VM boot time.
  2. First-attempt wait 90s -> 180s after a window opens (slots > 10) — the rush is heaviest in the first minutes; the attempt takes ~2 min and the window is 15 min, so waiting costs nothing while slots are plentiful.
  3. Readiness verified: watcher pid 7128 live with the new code, self-test + submit-resume mock PASSED, wallet CONNECTED, Dev Mode on until 2026-11-22, BNB 0.01908021.
  4. Session expiry is the one hard deadline the user must act on: braham session expires 2026-11-16 20:22:14 WAT — after that the watcher cannot attempt until a fresh login. Dev Mode runs to 2026-11-22.
- Score: 6 windows seen, 6 lost (2077200-2077205). Each fix has moved the failure one step further (start -> resume -> submit stage 1 -> submit stage 2 -> stage 3 VDF). The stage-2 response loss is the last known fatal gap; the 180s wait is the mitigation.
