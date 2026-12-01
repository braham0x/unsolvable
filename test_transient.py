"""Mock tests for transient server failures (INTERNAL / HTTP 5xx).

Window 2077300 was lost 2026-11-15 23:21 WAT because a start_attempt
INTERNAL error fell into run_attempt's catch-all and marked the window
failed, with 45 slots and ~11 min still open. These tests prove the fix:
INTERNAL is transient (monitor retries while the window is open), a
submit INTERNAL re-submits, and a double-lost submit recovers via
get_attempt resume.

Run: ./.venv/bin/python test_transient.py
Uses a TEMPORARY state file — never the live state.json.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import runner
from runner import MockApi, run_attempt
from client import ApiError

runner.STATE_FILE = os.path.join(tempfile.mkdtemp(prefix="unsolvable-transient-"),
                                 "state.json")


class InternalOnStart(MockApi):
    """First start_attempt raises INTERNAL, then behaves normally."""
    def __init__(self):
        super().__init__()
        self._failed_once = False

    def start_attempt(self, token):
        if not self._failed_once:
            self._failed_once = True
            raise ApiError("INTERNAL", {"code": "INTERNAL",
                                        "message": "internal error"})
        return super().start_attempt(token)


class InternalOnSubmit(MockApi):
    """First stage-1 submit raises INTERNAL, then behaves normally."""
    def __init__(self):
        super().__init__()
        self._failed_once = False

    def submit_answer(self, token, attempt_id, stage, answer):
        if stage == 1 and not self._failed_once:
            self._failed_once = True
            raise ApiError("INTERNAL", {"code": "INTERNAL",
                                        "message": "internal error"})
        return super().submit_answer(token, attempt_id, stage, answer)


class InternalOnSubmitTwice(MockApi):
    """Stage-1 submit raises INTERNAL twice; get_attempt then reports
    stage 2 (the first submit was accepted, both responses lost)."""
    def __init__(self):
        super().__init__()
        self._fails = 0

    def submit_answer(self, token, attempt_id, stage, answer):
        if stage == 1 and self._fails < 2:
            self._fails += 1
            raise ApiError("INTERNAL", {"code": "INTERNAL",
                                        "message": "internal error"})
        return super().submit_answer(token, attempt_id, stage, answer)

    def get_attempt(self, token, attempt_id):
        return {"attemptId": attempt_id, "status": "ACTIVE", "stage": 2,
                "type": "subset", "numbers": self._stage2_numbers,
                "target": self._stage2_target}


def main():
    # 1. start_attempt INTERNAL -> transient (monitor retries, window NOT spent)
    api = InternalOnStart()
    permit, outcome, info = run_attempt(api, {"attempted_windows": []})
    assert outcome == "transient" and permit is None, (outcome, info)
    print("PASS: start_attempt INTERNAL -> transient")

    # 2. Retry on the SAME api (flag already spent) -> full permit
    permit, outcome, info = run_attempt(api, {"attempted_windows": []})
    assert outcome == "permit" and permit, (outcome, info)
    print("PASS: retry after INTERNAL -> permit")

    # 3. Submit INTERNAL once -> re-submit recovers -> permit
    permit, outcome, info = run_attempt(InternalOnSubmit(), {"attempted_windows": []})
    assert outcome == "permit" and permit, (outcome, info)
    print("PASS: submit INTERNAL once -> re-submit -> permit")

    # 4. Submit INTERNAL twice -> resume via get_attempt -> permit
    permit, outcome, info = run_attempt(InternalOnSubmitTwice(),
                                        {"attempted_windows": []})
    assert outcome == "permit" and permit, (outcome, info)
    print("PASS: submit INTERNAL twice -> resume -> permit")

    print("ALL TRANSIENT TESTS PASSED")


if __name__ == "__main__":
    main()
