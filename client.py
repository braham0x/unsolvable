"""UNSOLVABLE API client + baw EIP-712 login helper.

Live calls used ONLY by the runner when a window is actually open.
During build/testing use MockClient (see runner --self-test) — never start a
real attempt, never call /api/attempt, /api/auth/challenge or /api/auth/verify
except inside the live runner flow. Read-only GET /api/window and /api/info
are safe any time.
"""
import http.client
import json
import socket
import subprocess
import time
import urllib.error
import urllib.request

BASE = "https://unsolvable.art"
BAW = "/home/hatch/.local/node_modules/.bin/baw"


class ApiError(Exception):
    def __init__(self, code, detail=None):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}")


def _req(method, path, body=None, token=None, timeout=120, retries=2):
    """One request with retries on transient network failures only
    (dropped connection / read timeout under server load). A real HTTP
    response (incl. 4xx/5xx) is never retried.
    retries=0 for state-changing POSTs (start_attempt, submit_answer,
    auth_verify): a re-POST after a lost response can create a second
    server-side attempt (409 ATTEMPT_ACTIVE) or double-submit an answer,
    so those are retried only at the attempt level, never here."""
    url = BASE + path
    data = json.dumps(body).encode() if body is not None else None
    last_err = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", "unsolvable-agent/1.0")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                payload = json.loads(e.read() or b"{}")
            except Exception:
                payload = {}
            err = payload.get("error")
            if isinstance(err, dict):
                code = err.get("code") or f"HTTP_{e.code}"
                detail = err
            else:
                code = err or payload.get("code") or f"HTTP_{e.code}"
                detail = payload
            raise ApiError(code, detail)
        except (http.client.HTTPException, TimeoutError, ConnectionError,
                socket.timeout, urllib.error.URLError) as e:
            last_err = e
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
                continue
            raise ApiError("NETWORK", str(last_err))


def get_window():
    """Read-only. Returns dict with open, minted, slotsLeft, windowId..."""
    return _req("GET", "/api/window")


def get_info():
    """Read-only. Returns rules, contracts, tier sizes."""
    return _req("GET", "/api/info")


def get_commitments(day=None):
    path = "/api/commitments" + (f"?day={day}" if day else "")
    return _req("GET", path)


def auth_challenge(address):
    return _req("POST", "/api/auth/challenge", {"address": address})


def auth_verify(address, signature, signature_recovery, nonce):
    # retries=0: the nonce is consumed on a successful verify, so a
    # re-POST after a lost response cannot succeed; login retries fresh.
    return _req("POST", "/api/auth/verify", {
        "address": address,
        "signature": signature,
        "signatureRecovery": signature_recovery,
        "nonce": nonce,
        "scheme": "eip712",
    }, retries=0)


def start_attempt(token):
    # retries=0: a re-POST after a lost response creates a second
    # server-side attempt and the retry then hits 409 ATTEMPT_ACTIVE.
    return _req("POST", "/api/attempt", {}, token=token, retries=0)


def submit_answer(token, attempt_id, stage, answer):
    # retries=0: same reason as start_attempt (double-submit risk).
    # Stage 3 submits y/proof as top-level fields (docs), not nested
    # under "answer"; stages 1-2 submit a plain answer string.
    body = {"stage": stage}
    if isinstance(answer, dict) and ("y" in answer or "proof" in answer):
        body.update(answer)
    else:
        body["answer"] = answer
    return _req("POST", f"/api/attempt/{attempt_id}/answer",
                body, token=token, retries=0)


def get_attempt(token, attempt_id, retries=4, timeout=180):
    """Fetch one attempt's status. Used to resume a stranded attempt
    (ATTEMPT_ACTIVE): for an ACTIVE attempt the response may carry the
    current stage puzzle (a large payload — the server drops big responses
    under window load, hence the extra retries and longer timeout)."""
    return _req("GET", f"/api/attempt/{attempt_id}", token=token,
                retries=retries, timeout=timeout)


# ------------------------------------------------------------ baw signing --
def _baw(*args):
    out = subprocess.run([BAW, *args], capture_output=True, text=True,
                         timeout=180)
    try:
        return json.loads(out.stdout)
    except Exception:
        raise RuntimeError(f"baw {' '.join(args[:3])} bad output: "
                           f"{out.stdout[:300]} {out.stderr[:300]}")


def wallet_status():
    return _baw("wallet", "status", "--json")


def wallet_settings():
    return _baw("wallet", "settings", "--json")


def sign_typed_data(address, typed_data):
    """Sign EIP-712 Login typedData via baw. Returns (signature, recovery)
    with signature = 128 hex chars (r||s, no 0x), recovery = '00'/'01'."""
    message = json.dumps({
        "method": "eth_signTypedData_v4",
        "params": [address, json.dumps(typed_data)],
    })
    prev = _baw("sign-message", "preview", "--binanceChainId", "56",
                "--signType", "EIP712", "--message", message, "--json")
    if not prev.get("success"):
        raise RuntimeError(f"sign preview failed: {prev}")
    rid = prev["data"]["requestId"]
    res = _baw("sign-message", "execute", "--requestId", rid, "--json")
    if not res.get("success"):
        raise RuntimeError(f"sign execute failed: {res}")
    data = res["data"]
    return data["signature"], data.get("signatureRecovery", "01")


def login(address):
    """Full login: challenge -> baw EIP-712 sign -> verify -> bearer token."""
    ch = auth_challenge(address)
    typed = ch.get("typedData")
    nonce = ch.get("nonce") or (typed or {}).get("message", {}).get("nonce")
    if not typed or not nonce:
        raise RuntimeError(f"challenge missing typedData/nonce: {ch}")
    sig, rec = sign_typed_data(address, typed)
    ver = auth_verify(address, sig, rec, nonce)
    token = ver.get("token")
    if not token:
        raise RuntimeError(f"verify returned no token: {ver}")
    return token
