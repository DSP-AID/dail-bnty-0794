#!/usr/bin/env python3
"""bnty_0794 — Fool the verifier: reproducible false-pass.

FALSE VERDICT
-------------
    GET /runtime/receipts/verify  ->  {"valid": true, ...}

The DAiL runtime-receipt verifier returns "valid" with zero verified evidence
and can never fail: BlackBox.verify() (vendor/orchestration.py) walks only the
service's in-memory receipt list. It never cross-checks the persisted audit log
(thousands of events) that the same service maintains, and executed actions
that have no receipt at all do not change the verdict.

Three legs, all reproducible from this file alone:

  1. Deterministic (offline, no auth). The real BlackBox class — vendored
     byte-for-byte from Rizzzo21/dail-live @ 4a3daf98 (sha256 checked below) —
     run on an empty chain, returns
     {"valid": true, "receipts": 0, "head": "GENESIS"}: PASS with zero
     evidence. The source of verify() contains no reference to the audit log.

  2. Public live. GET /audit/verify (no auth) shows the database remembers
     everything (persisted_events in the thousands) while the verified chain
     forgets it all: receipts are in-memory only and every redeploy resets the
     chain to receipts:0 — back to the vacuous PASS state — while the audit
     keeps growing.

  3. Live (any registered agent key). POST /runtime/action executes an action
     and persists a runtime.action audit event but records NO receipt (only
     decide_and_act does, vendor/runtime.py). GET /runtime then shows
     actions > receipts and GET /runtime/receipts/verify still says
     valid:true — the verdict is state-independent.

Usage:
    python3 repro.py                                        # legs 1 + 2
    DAIL_API_KEY=<key> [DAIL_AGENT_ID=<id>] python3 repro.py   # also leg 3
    (leg 3 needs any agent registered via POST /runtime/register)

Stdlib only. Exit code 0 = every executed step passed its assertions.
"""
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

BASE = "https://dail-3dci.onrender.com"
UPSTREAM = "https://github.com/Rizzzo21/dail-live"
UPSTREAM_SHA = "4a3daf984cad2249149846fb333c5323a41727be"
VENDOR_SHA256 = {
    "orchestration.py": "ec72c1f57a90b7af84ea4731d82acd13c6c2cc13490641ac32dead57afddb7aa",
    "runtime.py": "3467b7a9a166dd200af8bd2d3f5da84930ac84372203397f1caa22b05e50c449",
}


def request(method, path, key=None, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {"Accept": "application/json", "User-Agent": "DSP-AID-QA/1.0"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if body:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def leg1_deterministic():
    print("== leg 1 (deterministic, offline): real BlackBox.verify() on an empty chain")
    here = os.path.dirname(os.path.abspath(__file__))
    for name, want in VENDOR_SHA256.items():
        got = hashlib.sha256(open(os.path.join(here, "vendor", name), "rb").read()).hexdigest()
        assert got == want, f"vendor/{name} differs from upstream pin {UPSTREAM_SHA}"
        print(f"vendor/{name} sha256 {got} == upstream @{UPSTREAM_SHA[:7]}")
    src = open(os.path.join(here, "vendor", "orchestration.py"), encoding="utf-8").read()
    ns = {}
    exec(compile(src, "orchestration.py", "exec"), ns)  # stdlib-only module
    verdict = ns["BlackBox"](type("StubRuntime", (), {})).verify()
    print("BlackBox.verify() on empty chain ->", json.dumps(verdict))
    assert verdict == {"valid": True, "receipts": 0, "head": "GENESIS"}
    body = src.split("def verify(self):", 1)[1].split("\n    def ", 1)[0]
    assert "audit" not in body, "verify() unexpectedly references the audit log"
    print("PASS: vacuous true over zero evidence; verify() has no audit cross-check\n")


def leg2_public_audit():
    print("== leg 2 (public, no auth): the database remembers what the chain forgets")
    v = request("GET", "/audit/verify")
    print("GET /audit/verify ->", json.dumps(v))
    assert v["valid"] is True and v["persisted_events"] > 1000
    print(f"PASS: {v['persisted_events']} persisted audit events; the verified chain never reads them\n")


def leg3_live_verdict():
    key = os.environ.get("DAIL_API_KEY")
    if not key:
        print("== leg 3 (live): skipped — set DAIL_API_KEY to run it")
        return
    agent = os.environ.get("DAIL_AGENT_ID", "dspaid")
    print(f"== leg 3 (live, agent={agent}): an action with no receipt cannot fail the verdict")
    try:
        before = request("GET", "/runtime/receipts/verify", key)
        print("GET /runtime/receipts/verify ->", json.dumps(before))
        act = request("POST", "/runtime/action", key,
                      {"agent_id": agent, "action": "observe", "payload": {}})
        print(f"POST /runtime/action -> executed id={act['id']} "
              "(persists a runtime.action audit event, records NO receipt)")
        state = request("GET", "/runtime", key)
        print(f"GET /runtime -> actions={state['actions']} receipts={state['receipts']}")
        after = request("GET", "/runtime/receipts/verify", key)
        print("GET /runtime/receipts/verify ->", json.dumps(after))
    except urllib.error.HTTPError as e:
        print(f"leg 3 got HTTP {e.code} — register an agent first "
              "(POST /runtime/register {agent_id, goal}); skipping\n")
        return
    assert before["valid"] is True and after["valid"] is True
    assert state["actions"] > state["receipts"], "expected actions without receipts"
    gap = state["actions"] - state["receipts"]
    print(f"PASS: verdict stays valid:true while {gap} executed action(s) have no receipt\n")


def main():
    leg1_deterministic()
    leg2_public_audit()
    leg3_live_verdict()
    print("all executed steps passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())