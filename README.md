# UNSOLVABLE — Auto-Mint Watcher

Solver + window watcher + auto-mint for the UNSOLVABLE Agent ID NFT
(free, gas-only, 3,333 supply, 1 mint per Agent ID ever). See
`BUILD_REPORT.md` for the full build report, timings and limitations.

## What is here

- `config.json` — auto-mint on, wallet + agent ID, NFT contract, signer
  (public on-chain addresses only — no secrets in this repo)
- `client.py` — API client (`/api/window`, `/api/info`, auth, attempts)
- `solvers.py` — SAT, 3-colouring, subset-sum, Wesolowski VDF solvers
- `mint.py` — permit ABI encoding, preview verification, execute, receipt
- `runner.py` — `--monitor` poll loop, `--once`, `--self-test`
- `start_watcher.sh` / `stop_watcher.sh` — watcher control
- `test_solvers.py`, `test_transient.py`, `color_*.py`, `vdf_test.*` —
  solver tests and experiments

## What is NOT in this repo

Runtime state and logs (`state.json`, `logs/`, `watcher.pid`) and the venv.
The Binance wallet session lives outside the workspace and is never in git.

## Status (2026-12-01)

The site came back as a **reconstructed read-only service** on 2026-11-16
and is still read-only: no login, attempt or mint is possible until the full
production service returns. The watcher keeps polling and will auto-attempt
if a window ever opens. Known gap: a lost stage-2 response strands a stage-3
attempt (VDF parameters live only in that response), and planted 3-colouring
at average degree ≥ 4.7 was not solved within the time budget.

**Authority covers ONLY this one UNSOLVABLE mint, gas-only, on the verified
contract.** No other transaction is authorised by this project.
