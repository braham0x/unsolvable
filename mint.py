"""UNSOLVABLE mint: ABI-encode mint(permit, signature), preview-verify via
baw contract-call, execute, verify receipt + on-chain ownership.

Safety: the preview is verified BEFORE any execute — it must be the
UNSOLVABLE NFT contract, value 0, minter == our wallet, no approvals, no
authority changes, no ERC20 movement. Anything else -> STOP, no execute.
"""
import json
import subprocess
import time
import urllib.request

from Crypto.Hash import keccak

BAW = "/home/hatch/.local/node_modules/.bin/baw"
NFT = "0x9e95Da84f1bcc8E5570DAAc99A37EB3f95270904"
RPC = "https://bsc-dataseed.bnbchain.org/"

# mint((address,uint256,uint64,uint8,uint8,uint32,uint16,bytes32,uint64,bytes32),bytes)
_MINT_SIG = "mint((address,uint256,uint64,uint8,uint8,uint32,uint16,bytes32,uint64,bytes32),bytes)"


def _selector(sig):
    k = keccak.new(digest_bits=256)
    k.update(sig.encode())
    return k.digest()[:4]


def _u256(v):
    return int(v).to_bytes(32, "big")


def _addr(a):
    return bytes.fromhex(a[2:] if a.startswith("0x") else a)


def _bytes32(b):
    raw = bytes.fromhex(b[2:] if b.startswith("0x") else b)
    assert len(raw) == 32, f"bytes32 wrong length: {len(raw)}"
    return raw


def build_mint_calldata(permit, signature):
    """permit: dict with minter, agentId, windowId, difficulty, puzzleType,
    solveTime, attempts, solutionHash, deadline, nonce. signature: hex str."""
    p = permit
    fields = b"".join([
        _u256(int(_addr(p["minter"]).hex(), 16)),
        _u256(int(p["agentId"])),
        _u256(int(p["windowId"])),
        _u256(int(p["difficulty"])),
        _u256(int(p["puzzleType"])),
        _u256(int(p["solveTime"])),
        _u256(int(p["attempts"])),
        _bytes32(p["solutionHash"]),
        _u256(int(p["deadline"])),
        _bytes32(p["nonce"]),
    ])
    sig = bytes.fromhex(signature[2:] if signature.startswith("0x") else signature)
    tuple_head = _u256(0x20) + _u256(0x20 + 10 * 32)  # offsets to tuple, bytes
    bytes_part = _u256(len(sig)) + sig + b"\x00" * ((-len(sig)) % 32)
    return "0x" + (_selector(_MINT_SIG) + tuple_head + fields + bytes_part).hex()


def _baw(*args):
    out = subprocess.run([BAW, *args], capture_output=True, text=True,
                         timeout=180)
    try:
        return json.loads(out.stdout)
    except Exception:
        raise RuntimeError(f"baw bad output: {out.stdout[:300]} {out.stderr[:300]}")


def preview_mint(from_addr, calldata):
    return _baw("contract-call", "preview", "--binanceChainId", "56",
                "--from", from_addr, "--to", NFT, "--value", "0",
                "--inputData", calldata, "--json")


def verify_preview(preview, from_addr, permit):
    """Return (ok, [reasons]). Must be clean or we do NOT execute."""
    problems = []
    if not preview.get("success"):
        return False, [f"preview failed: {preview}"]
    d = preview.get("data", {})
    parsed = d.get("parsedTx", {}) or {}
    sim = d.get("simulationResult", {}) or {}
    risks = d.get("risks", {}) or {}
    to_addr = (parsed.get("contractAddress") or parsed.get("to") or "").lower()
    if to_addr != NFT.lower():
        problems.append(f"preview target {to_addr} != NFT {NFT}")
    if parsed.get("recipient") and parsed["recipient"].lower() != from_addr.lower():
        problems.append(f"preview recipient {parsed['recipient']} != wallet")
    if sim.get("simulationErrorDetail"):
        problems.append(f"simulation error: {sim['simulationErrorDetail']}")
    if sim.get("authorityChanges"):
        problems.append(f"authority changes: {sim['authorityChanges']}")
    if sim.get("allowanceChanges"):
        problems.append(f"allowance changes: {sim['allowanceChanges']}")
    for ch in sim.get("balanceChanges", []) or []:
        if ch.get("tokenType") == "Erc20":
            problems.append(f"ERC20 balance change in mint sim: {ch}")
    if risks.get("riskDetails") or risks.get("riskBehaviors"):
        problems.append(f"risks flagged: {risks}")
    if permit and str(permit.get("minter", "")).lower() != from_addr.lower():
        problems.append("permit minter != wallet")
    return (not problems), problems


def execute_mint(request_id):
    res = _baw("contract-call", "execute", "--requestId", request_id, "--json")
    if not res.get("success"):
        raise RuntimeError(f"mint execute failed: {res}")
    return res["data"]


def _rpc(method, params):
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                          "params": params}).encode()
    req = urllib.request.Request(RPC, data=payload,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read())


def wait_receipt(tx_hash, timeout_s=120):
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        rec = _rpc("eth_getTransactionReceipt", [tx_hash]).get("result")
        if rec:
            return rec
        time.sleep(3)
    raise TimeoutError(f"no receipt for {tx_hash} after {timeout_s}s")


def _eth_call(to, data):
    r = _rpc("eth_call", [{"to": to, "data": data}, "latest"])
    return r.get("result", "0x")


def token_of_agent(agent_id):
    sel = _selector("tokenOfAgent(uint256)")
    data = "0x" + (sel + _u256(int(agent_id))).hex()
    return int(_eth_call(NFT, data), 16)


def owner_of(token_id):
    sel = _selector("ownerOf(uint256)")
    data = "0x" + (sel + _u256(int(token_id))).hex()
    raw = _eth_call(NFT, data)
    return "0x" + raw[-40:]


def verify_mint_onchain(agent_id, wallet):
    """After a mint receipt: tokenOfAgent must be non-zero and owned by us."""
    tid = token_of_agent(agent_id)
    if not tid:
        return False, 0, None
    owner = owner_of(tid)
    return owner.lower() == wallet.lower(), tid, owner
