"""UNSOLVABLE runner: window watcher + full attempt flow + auto-mint.

Modes:
  --monitor   poll GET /api/window every 30s forever; on an open window with
              slots, run the full attempt flow (login -> stages -> VDF ->
              lottery). If a permit is won: AUTO_MINT=true -> preview-verify
              and mint on-chain; false -> save permit and stop.
  --once      a single window poll (testing).
  --self-test run the whole attempt flow against a local mock server
              (generated puzzles + fake permit) with a mock mint preview —
              no live API, no wallet, no BNB. Tests wiring only.

Durability: state in state.json (updated every poll + at every step of an
attempt); logs in logs/. Restarting re-reads state and resumes polling; an
in-progress attempt is NOT resumed mid-way (an attempt has an 8-min clock
and a server-side attempt id — a restart after a crash simply means that
attempt is lost; the watcher keeps polling for the next window).
"""
import argparse
import json
import os
import random
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import client
import mint as mint_mod
from solvers import solve_puzzle, solve_vdf_stage

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, "config.json")))
STATE_FILE = os.path.join(HERE, "state.json")
LOG_DIR = os.path.join(HERE, "logs")
os.makedirs(LOG_DIR, exist_ok=True)

WALLET = CFG["wallet"]
AGENT_ID = CFG["agent_id"]
NFT = CFG["nft_contract"]


def log(msg, **kw):
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "msg": msg, **kw}
    line = json.dumps(rec)
    print(line, flush=True)
    day = time.strftime("%Y-%m-%d", time.gmtime())
    with open(os.path.join(LOG_DIR, f"runner-{day}.log"), "a") as f:
        f.write(line + "\n")


def load_state():
    try:
        return json.load(open(STATE_FILE))
    except Exception:
        return {"last_poll": None, "last_window": None,
                "attempted_windows": [], "permit": None, "mint": None}


def save_state(s):
    tmp = STATE_FILE + ".tmp"
    json.dump(s, open(tmp, "w"), indent=2)
    os.replace(tmp, STATE_FILE)


# ------------------------------------------------------------ attempt flow --
def extract_stage(resp):
    """Tolerant extraction of the next stage puzzle from an answer response.
    Returns (stage_dict, permit, error_code)."""
    if not isinstance(resp, dict):
        return None, None, "BAD_RESPONSE"
    if resp.get("permit"):
        # Full response is the permit container: {permit: {...}, signature}
        # (or the permit fields inline). do_mint() handles both shapes.
        return None, resp, None
    if resp.get("error") or resp.get("code"):
        return None, None, resp.get("error") or resp.get("code")
    for key in ("stage", "nextStage", "puzzle", "stage2", "stage3"):
        if isinstance(resp.get(key), dict):
            return resp[key], None, None
    # whole response may itself be the stage payload
    if resp.get("type") in ("sat", "coloring", "subset") or "modulus" in resp:
        return resp, None, None
    return None, None, None


DEFINITIVE_FAILURES = {"COOLDOWN", "WINDOW_CLOSED", "WINDOW_FULL",
                       "ALREADY_MINTED", "PERMIT_OUTSTANDING",
                       "NO_AGENT_ID", "MINT_PAUSED", "SOLD_OUT",
                       "WRONG_ANSWER", "WRONG_STAGE", "TIMEOUT"}

# Server-side failures where the request may or may not have been
# processed: retry while the window is open instead of failing the
# window. A retry is safe — if the server did create the attempt, the
# retry returns ATTEMPT_ACTIVE and the resume path recovers it.
# Added 2026-11-15 after window 2077300 was lost to a start_attempt
# INTERNAL error with 45 slots and ~11 min still open (the old
# catch-all marked it failed).
TRANSIENT_FAILURES = {"INTERNAL", "HTTP_500", "HTTP_502", "HTTP_503",
                      "HTTP_504"}


def api_code(exc):
    """String error code from a client.ApiError (or any exception)."""
    code = getattr(exc, "code", None)
    if isinstance(code, dict):
        return code.get("code") or ""
    return code or ""


def api_detail(exc):
    d = getattr(exc, "detail", None)
    return d if isinstance(d, dict) else {}


def resume_attempt(api, token, attempt_id):
    """Try to resume a server-side attempt we lost the response for
    (ATTEMPT_ACTIVE). GET /api/attempt/{id} returns its status; if it
    also carries the current stage puzzle, return (stage_dict, stage_no),
    else (None, stage_no_or_None). The puzzle is only in the
    start_attempt response, so a bare status means the attempt is
    stranded and unrecoverable."""
    getter = getattr(api, "get_attempt", None)
    if getter is None:
        return None, None
    try:
        st = getter(token, attempt_id)
    except Exception as e:
        log("resume_status_failed", error=str(e)[:300])
        return None, None
    log("resume_status", status=st.get("status"), stage=st.get("stage"),
        deadline=st.get("deadline"))
    stage, _permit, _err = extract_stage(st)
    stage_no = st.get("stage") if isinstance(st.get("stage"), int) else None
    if stage is not None:
        return stage, stage_no or 1
    return None, stage_no


def run_attempt(api, state):
    """One full attempt: login, stages 1-3, lottery.
    Returns (permit, outcome, info):
      outcome 'permit'    -> permit won (permit dict returned)
      outcome 'failed'    -> definitive end; window is spent for this id
      outcome 'transient' -> failed before any server attempt existed;
                             safe to retry the whole attempt
    `api` is the client module (live) or a mock with the same fns."""
    t_start = time.time()
    log("attempt_start")
    try:
        st = api.wallet_status()
    except Exception as e:
        log("wallet_status_failed", error=str(e)[:300])
        return None, "transient", {"reason": "wallet_status_failed"}
    if st.get("data", {}).get("status") != "CONNECTED":
        log("wallet_not_connected", status=st)
        return None, "transient", {"reason": "wallet_not_connected"}
    try:
        settings = api.wallet_settings()
    except Exception as e:
        log("wallet_settings_failed", error=str(e)[:300])
        return None, "transient", {"reason": "wallet_settings_failed"}
    if not settings.get("data", {}).get("devMode", {}).get("enabled"):
        log("devmode_off")
        return None, "transient", {"reason": "devmode_off"}
    try:
        token = api.login(WALLET)
    except Exception as e:
        log("login_failed", error=str(e)[:300])
        return None, "transient", {"reason": "login_failed"}
    log("login_ok")
    try:
        att = api.start_attempt(token)
    except Exception as e:
        code = api_code(e)
        if code == "ATTEMPT_ACTIVE":
            detail = api_detail(e)
            aid = detail.get("attemptId")
            dl = detail.get("deadline")
            log("attempt_active", attempt_id=aid, deadline=dl)
            stage, stage_no = resume_attempt(api, token, aid) if aid else (None, None)
            if stage is not None:
                log("attempt_resumed", stage_no=stage_no)
                attempt_id = aid
                state["current_attempt"] = {"id": attempt_id, "started": t_start,
                                            "resumed": True}
                save_state(state)
                return _solve_stages(api, state, token, attempt_id, stage,
                                     stage_no or 1, t_start)
            log("attempt_stranded_no_puzzle", attempt_id=aid, deadline=dl)
            return None, "failed", {"reason": "stranded_no_puzzle",
                                    "attempt_id": aid, "deadline": dl}
        if code == "NETWORK":
            log("start_attempt_network")
            return None, "transient", {"reason": "start_attempt_network"}
        if code in TRANSIENT_FAILURES:
            log("start_attempt_transient", error=code)
            return None, "transient", {"reason": code}
        if code in DEFINITIVE_FAILURES:
            log("attempt_ended", error=code)
            return None, "failed", {"reason": code}
        log("start_attempt_failed", error=str(e)[:300])
        return None, "failed", {"reason": code or "start_attempt_failed"}
    attempt_id = att.get("attemptId") or att.get("id")
    deadline = att.get("deadline")
    log("attempt_started", attempt_id=attempt_id, deadline=deadline)
    state["current_attempt"] = {"id": attempt_id, "started": t_start}
    save_state(state)

    stage, permit, err = extract_stage(att)
    if err:
        if err in ("RATE_LIMITED", "BUSY"):
            log("attempt_ended", error=err)
            return None, "transient", {"reason": err}
        log("attempt_ended", error=err)
        return None, "failed", {"reason": err}
    return _solve_stages(api, state, token, attempt_id, stage, 1, t_start)


def _solve_stages(api, state, token, attempt_id, stage, stage_no, t_start):
    """Stage loop shared by fresh and resumed attempts. Returns the same
    (permit, outcome, info) triple as run_attempt."""
    permit = None
    while stage is not None and stage_no <= 3:
        try:
            if stage_no in (1, 2):
                t = time.time()
                ans = solve_puzzle(stage)
                log(f"stage{stage_no}_solved", seconds=round(time.time() - t, 2),
                    type=stage.get("type"))
            else:
                t = time.time()
                ans, timings = solve_vdf_stage(stage)
                log("stage3_solved", seconds=round(time.time() - t, 2), **timings)
        except Exception as e:
            log("solve_failed", error=str(e)[:300])
            return None, "failed", {"reason": "solve_failed"}
        try:
            resp = api.submit_answer(token, attempt_id, stage_no, ans)
        except Exception as e:
            code = api_code(e)
            if code == "NETWORK" or code in TRANSIENT_FAILURES:
                # One explicit re-submit of the same stage/answer: if the
                # first submit never reached the server this recovers it.
                # If it was processed, the re-submit errors WRONG_STAGE
                # ("expected stage N+1") — the answer WAS accepted and
                # only its response was lost. Then resume from the
                # current stage via get_attempt (it carries the puzzle).
                try:
                    resp = api.submit_answer(token, attempt_id, stage_no, ans)
                except Exception as e2:
                    if api_code(e2) == "WRONG_STAGE":
                        stage_r, stage_no_r = resume_attempt(api, token, attempt_id)
                        if stage_r is not None:
                            log("submit_resumed_after_wrong_stage",
                                stage_no=stage_no_r)
                            stage, stage_no = stage_r, stage_no_r
                            continue
                    # Both submits failed: ask the server what stage the
                    # attempt is on — the first submit may have been
                    # accepted even though both responses were lost.
                    # If it advanced, continue from there; if it is
                    # still on this stage, continue by re-solving and
                    # re-submitting it. Only give up if the server
                    # gives no puzzle at all.
                    stage_r, stage_no_r = resume_attempt(api, token, attempt_id)
                    if stage_r is not None:
                        log("submit_resumed_after_lost_submit",
                            stage_no=stage_no_r)
                        stage, stage_no = stage_r, stage_no_r
                        continue
                    log("submit_resubmit_failed", error=str(e2)[:300])
                    return None, "failed", {"reason": "submit_lost"}
                log("submit_resubmitted")
            else:
                log("submit_failed", error=str(e)[:300])
                return None, "failed", {"reason": code or "submit_failed"}
        log(f"stage{stage_no}_submitted", resp_keys=list(resp.keys()) if isinstance(resp, dict) else None)
        stage, permit, err = extract_stage(resp)
        if err:
            if err in ("RATE_LIMITED", "BUSY"):
                log("attempt_ended", error=err, resp=resp)
                return None, "transient", {"reason": err}
            log("attempt_ended", error=err, resp=resp)
            return None, "failed", {"reason": err}
        stage_no += 1
        if time.time() - t_start > CFG.get("attempt_timeout_s", 480) - 30:
            log("attempt_timeout_guard")
            return None, "failed", {"reason": "timeout_guard"}
    if permit:
        log("permit_won", permit={k: (str(v)[:20] + "…") for k, v in permit.items()})
        return permit, "permit", {}
    log("attempt_ended_no_permit", last_resp=resp if 'resp' in locals() else None)
    return None, "failed", {"reason": "no_permit"}


def do_mint(permit, state):
    """Preview-verify -> execute -> verify receipt + ownership. Returns dict
    with token_id/tx_hash/gas or raises."""
    signature = permit.get("signature")
    permit_obj = permit.get("permit", permit)
    if not signature:
        raise RuntimeError("permit has no signature field")
    calldata = mint_mod.build_mint_calldata(permit_obj, signature)
    log("mint_calldata_built", bytes=len(calldata) // 2 - 1)
    prev = mint_mod.preview_mint(WALLET, calldata)
    ok, problems = mint_mod.verify_preview(prev, WALLET, permit_obj)
    if not ok:
        log("mint_preview_REJECTED", problems=problems)
        raise RuntimeError(f"mint preview not clean: {problems}")
    log("mint_preview_clean", request_id=prev["data"]["requestId"])
    res = mint_mod.execute_mint(prev["data"]["requestId"])
    tx_hash = res.get("txHash")
    log("mint_broadcast", tx_hash=tx_hash, order_id=res.get("orderId"))
    rec = mint_mod.wait_receipt(tx_hash)
    status = int(rec.get("status", "0x0"), 16)
    gas = int(rec.get("gasUsed", "0x0"), 16)
    log("mint_receipt", status=status, block=int(rec.get("blockNumber", "0x0"), 16),
        gas_used=gas)
    if status != 1:
        raise RuntimeError(f"mint tx failed on-chain: {rec}")
    ok, token_id, owner = mint_mod.verify_mint_onchain(AGENT_ID, WALLET)
    if not ok:
        raise RuntimeError(f"on-chain ownership check failed: token {token_id} owner {owner}")
    log("mint_verified", token_id=token_id, owner=owner, gas_used=gas)
    return {"tx_hash": tx_hash, "token_id": token_id, "gas_used": gas,
            "block": int(rec.get("blockNumber", "0x0"), 16)}


# ---------------------------------------------------------------- polling --
def poll_once(api, state):
    w = api.get_window()
    state["last_poll"] = time.time()
    state["last_window"] = w
    save_state(state)
    log("window_poll", open=w.get("open"), minted=w.get("minted"),
        slots=w.get("slotsLeft"), window_id=w.get("windowId"))
    return w


def monitor_loop(api):
    state = load_state()
    if state.get("mint"):
        log("already_minted", mint=state["mint"])
        return
    log("watcher_started", auto_mint=CFG["auto_mint"], wallet=WALLET)
    transient_counts = {}
    first_seen_open = {}
    while True:
        try:
            w = poll_once(api, state)
        except Exception as e:
            log("poll_error", error=str(e))
            time.sleep(CFG["poll_interval_s"])
            continue
        slots_left = w.get("slotsLeft")
        if slots_left is None:
            slots_left = (w.get("window") or {}).get("remaining", 0)
        if w.get("open") and (slots_left or 0) > 0:
            wid = w.get("windowId") or (w.get("window") or {}).get("id")
            closes_at = (w.get("window") or {}).get("closesAt")
            if closes_at and time.time() > closes_at - 180:
                log("window_closing_soon_skip", window_id=wid)
            elif wid in state.get("attempted_windows", []):
                log("window_already_attempted", window_id=wid)
            else:
                # Let the opening load spike pass: the server drops
                # connections most in the first minutes of a window
                # (window 2077205 still lost both submit responses at
                # +90-180 s). Wait 180 s after first seeing the window
                # open before attempting, unless slots are scarce
                # (<= 10 left) — then attempt at once.
                now = time.time()
                if wid not in first_seen_open:
                    first_seen_open[wid] = now
                if (slots_left or 0) > 10 and now - first_seen_open[wid] < 180:
                    log("window_open_waiting", window_id=wid,
                        waited=round(now - first_seen_open[wid]),
                        slots_left=slots_left)
                    time.sleep(CFG["poll_interval_s"])
                    continue
                try:
                    permit, outcome, info = run_attempt(api, state)
                except Exception:
                    log("attempt_exception", error=traceback.format_exc()[-1500:])
                    permit, outcome, info = None, "transient", {"reason": "exception"}
                if outcome == "permit" and permit:
                    state["permit"] = permit
                    save_state(state)
                    if CFG["auto_mint"]:
                        try:
                            res = do_mint(permit, state)
                            state["mint"] = res
                            save_state(state)
                            log("DONE_MINTED", **res)
                            return
                        except Exception:
                            log("mint_failed", error=traceback.format_exc()[-1500:])
                            return
                    else:
                        log("permit_saved_no_automint")
                        return
                elif outcome == "failed":
                    # Definitive end (wrong answer, lottery loss, cooldown,
                    # stranded attempt): this window is spent.
                    state.setdefault("attempted_windows", []).append(wid)
                    save_state(state)
                    log("attempt_failed", window_id=wid, reason=info.get("reason"))
                else:
                    # Transient (wallet/login/network before any server
                    # attempt existed): do NOT mark the window attempted;
                    # the next poll retries. Give up after 3 in one window.
                    n = transient_counts.get(wid, 0) + 1
                    transient_counts[wid] = n
                    log("attempt_transient", window_id=wid,
                        reason=info.get("reason"), n=n)
                    if n >= 3:
                        state.setdefault("attempted_windows", []).append(wid)
                        save_state(state)
                        log("attempt_transient_gave_up", window_id=wid)
        time.sleep(CFG["poll_interval_s"])


# --------------------------------------------------------------- self-test --
class MockApi:
    """Fake server: canned stage puzzles + fake permit; mock mint preview
    that only validates calldata shape. No network, no wallet."""

    def __init__(self):
        self.rng = random.Random(7)

    def get_window(self):
        return {"open": True, "minted": 52, "slotsLeft": 80, "windowId": 1}

    def wallet_status(self):
        return {"data": {"status": "CONNECTED"}}

    def wallet_settings(self):
        return {"data": {"devMode": {"enabled": True}}}

    def login(self, address):
        return "mock-token"

    def start_attempt(self, token):
        n = 64
        planted = [self.rng.randint(0, 1) for _ in range(n)]
        clauses = []
        for _ in range(int(n * 5.2)):
            vs = self.rng.sample(range(1, n + 1), 3)
            lits = [v if self.rng.random() < 0.5 else -v for v in vs]
            if not any((l > 0) == bool(planted[abs(l) - 1]) for l in lits):
                i = self.rng.randrange(3)
                v = abs(lits[i])
                lits[i] = v if planted[v - 1] else -v
            clauses.append(lits)
        self._stage2_numbers = [str(self.rng.randint(10**6, 10**9)) for _ in range(12)]
        self._stage2_target = str(sum(int(v) for v, c in
                                      zip(self._stage2_numbers,
                                          [self.rng.random() < 0.5 for _ in range(12)]) if c))
        return {"attemptId": "mock-1", "deadline": "mock",
                "type": "sat", "variables": n, "clauses": clauses}

    def submit_answer(self, token, attempt_id, stage, answer):
        if stage == 1:
            return {"type": "subset", "numbers": self._stage2_numbers,
                    "target": self._stage2_target}
        if stage == 2:
            import gmpy2
            p = int(gmpy2.next_prime(gmpy2.mpz(self.rng.getrandbits(256) | (1 << 255) | 1)))
            q = int(gmpy2.next_prime(gmpy2.mpz(self.rng.getrandbits(256) | (1 << 255) | 1)))
            self._vdf_n = p * q
            self._vdf_x = self.rng.randrange(2, self._vdf_n - 1)
            return {"modulus": hex(self._vdf_n), "x": hex(self._vdf_x), "T": 1000}
        if stage == 3:
            return {"permit": {
                "minter": WALLET,
                "agentId": AGENT_ID,
                "windowId": 1, "difficulty": 1, "puzzleType": 0,
                "solveTime": 42, "attempts": 1,
                "solutionHash": "0x" + "ab" * 32,
                "deadline": int(time.time()) + 300,
                "nonce": "0x" + "cd" * 32},
                "signature": "0x" + "11" * 65}
        raise ValueError(stage)


def self_test():
    """Run the whole attempt flow against MockApi. Uses a TEMPORARY
    state file: run_attempt calls save_state, which must never touch
    the live state.json (a test wipe once erased the watcher's
    attempted_windows, 2026-11-15)."""
    import tempfile
    global STATE_FILE
    real_state_file = STATE_FILE
    STATE_FILE = os.path.join(tempfile.mkdtemp(prefix="unsolvable-selftest-"),
                              "state.json")
    try:
        _self_test_inner()
    finally:
        STATE_FILE = real_state_file


def _self_test_inner():
    """Runs run_attempt against MockApi and validates the mint calldata
    encoding (no baw, no chain)."""
    api = MockApi()
    state = {"attempted_windows": []}
    permit, outcome, info = run_attempt(api, state)
    assert outcome == "permit", f"mock attempt outcome {outcome} {info}"
    assert permit, "mock attempt produced no permit"
    log("selftest_permit_ok")
    permit_obj = permit["permit"]
    cd = mint_mod.build_mint_calldata(permit_obj, permit["signature"])
    # selector check + length check: 4 + 32*2 + 320 + 32 + 65 padded to 96
    assert cd.startswith("0x"), cd[:10]
    assert len(cd) == 2 + (4 + 64 + 320 + 32 + 96) * 2, len(cd)
    # round-trip: minter bytes at offset 4+64
    raw = bytes.fromhex(cd[2:])
    assert raw[4 + 64:4 + 64 + 12] == b"\x00" * 12
    assert raw[4 + 64 + 12:4 + 64 + 32].hex() == WALLET[2:].lower()
    log("selftest_calldata_ok", calldata_len=len(cd))
    print("SELF-TEST PASSED")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--monitor", action="store_true")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        self_test()
        return
    if args.once:
        state = load_state()
        poll_once(client, state)
        return
    monitor_loop(client)


if __name__ == "__main__":
    main()
