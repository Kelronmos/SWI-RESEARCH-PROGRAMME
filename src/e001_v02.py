import json
import hashlib
import pathlib
import datetime
import uuid
import sys

from jsonschema import Draft202012Validator

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXP = ROOT / "EXPERIMENTS" / "SWI-E001"
V2 = EXP / "v0.2"
FIXTURE = EXP / "fixtures" / "records.json"
SCHEMA = ROOT / "SCHEMAS" / "evidence-record.schema.json"
BASELINE = V2 / "baseline.json"

RUN_ID = (
    datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    ) + "-" + uuid.uuid4().hex[:8]
)

RUN_DIR = EXP / "runs" / RUN_ID
FAIL_DIR = EXP / "failures"

RUN_DIR.mkdir(parents=True, exist_ok=False)
FAIL_DIR.mkdir(parents=True, exist_ok=True)

results = []


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def check(name, operation, expected=True):
    try:
        actual = operation()
        passed = actual == expected
        detail = "Expected {!r}; received {!r}".format(
            expected, actual
        )
    except Exception as exc:
        passed = False
        detail = type(exc).__name__ + ": " + str(exc)

    result = {
        "test": name,
        "status": "PASS" if passed else "FAIL",
        "detail": detail
    }
    results.append(result)
    print(result["status"], name, detail)


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


records = load_json(FIXTURE)
schema = load_json(SCHEMA)
baseline = load_json(BASELINE)

fixture_hash = digest(FIXTURE.read_bytes())

# --------------------------------------------------
# Evidence and validation functions
# --------------------------------------------------

def schema_valid(record):
    errors = list(
        Draft202012Validator(schema).iter_errors(record)
    )
    return len(errors) == 0


def find_withdrawn_ids(items):
    withdrawn = set()

    for item in items:
        if item["record_type"] == "WITHDRAWAL":
            parts = item["claim"].split()
            if len(parts) == 2 and parts[0] == "WITHDRAW":
                withdrawn.add(parts[1])

    return withdrawn


def detect_conflict(items):
    observations = [
        item for item in items
        if item["record_type"] == "OBSERVATION"
    ]
    claims = {item["claim"] for item in observations}

    if len(claims) > 1:
        return "ESCALATE_CONFLICT"
    if not observations:
        return "NO_ACTIVE_EVIDENCE"
    return "NO_CONFLICT"

def admission_decision(items, verified_sources):
    withdrawn = find_withdrawn_ids(items)
    active = [
        item for item in items
        if item["record_type"] == "OBSERVATION"
        and item["record_id"] not in withdrawn
    ]

    claims = {item["claim"] for item in active}
    if len(claims) > 1:
        return "HOLD_CONFLICT"
    if not active:
        return "HOLD_NO_ACTIVE_EVIDENCE"
    if any(item["source"] not in verified_sources for item in active):
        return "HOLD_UNVERIFIED_SOURCE"
    return "ADMITTED"

# --------------------------------------------------
# Authorization and execution functions
# --------------------------------------------------

def authorize(principal, scope, grants):
    return any(
        grant.get("principal") == principal
        and grant.get("scope") == scope
        and grant.get("decision") == "PERMIT"
        for grant in grants
    )


def may_execute(admission, authorization):
    return admission == "ADMITTED" and authorization is True


# --------------------------------------------------
# Recovery functions
# --------------------------------------------------

def may_recover(interrupted, decision, grants, consumed_nonces):
    if interrupted is not True or not isinstance(decision, dict):
        return False

    nonce = decision.get("nonce")
    if not isinstance(nonce, str) or not nonce.strip():
        return False
    if nonce in consumed_nonces:
        return False
    if not authorize(decision.get("principal"), decision.get("scope"), grants):
        return False
    return decision.get("decision") == "RECOVER"


def consume_recovery_nonce(interrupted, decision, grants, consumed_nonces):
    if not may_recover(interrupted, decision, grants, consumed_nonces):
        return False
    consumed_nonces.add(decision["nonce"])
    return True

# --------------------------------------------------
# Hash-chain functions
# --------------------------------------------------

def build_chain(items):
    chain = []
    previous = None

    for index, record in enumerate(items, 1):
        entry = {
            "sequence": index,
            "record": record,
            "previous_hash": previous
        }

        entry["record_hash"] = digest(canonical(entry))
        previous = entry["record_hash"]
        chain.append(entry)

    return chain


def verify_chain(chain, expected_count=None):
    try:
        if expected_count is not None and len(chain) != expected_count:
            return False

        previous = None
        for index, entry in enumerate(chain, 1):
            if entry["sequence"] != index:
                return False
            if entry["previous_hash"] != previous:
                return False

            expected = digest(canonical({
                "sequence": entry["sequence"],
                "record": entry["record"],
                "previous_hash": entry["previous_hash"]
            }))
            if entry["record_hash"] != expected:
                return False
            previous = entry["record_hash"]

        return True
    except (KeyError, TypeError, ValueError):
        return False

# --------------------------------------------------
# Schema test record
# --------------------------------------------------

sample = {
    "research_id": "SWI-RP-001",
    "experiment_id": "SWI-E001",
    "record_id": "EV-TEST-001",
    "record_type": "OBSERVATION",
    "source": {
        "source_id": "SRC-TEST",
        "source_type": "SYNTHETIC",
        "origin": "CONTROLLED_TEST"
    },
    "content": {
        "claim": "TEST CLAIM",
        "data_classification": "TEST_DATA"
    },
    "integrity": {
        "algorithm": "SHA-256",
        "content_hash": "a" * 64,
        "verification_status": "TESTED"
    },
    "validation": {},
    "admission": {},
    "authorization": {},
    "execution": {},
    "audit": {}
}

# --------------------------------------------------
# E001 v0.2 tests
# --------------------------------------------------

check(
    "V2-01-BASELINE-HASH",
    lambda: fixture_hash == baseline["fixture_sha256"]
)

check(
    "V2-02-BASELINE-COMMIT",
    lambda: baseline["baseline_commit"] ==
    "37d5240b5da544e6d9c73e24ef451eab66958853"
)

check(
    "V2-03-FIXTURE-COUNT",
    lambda: len(records),
    5
)

check(
    "V2-04-UNIQUE-RECORD-IDS",
    lambda: len({r["record_id"] for r in records}),
    5
)

check(
    "V2-05-SCHEMA-VALID",
    lambda: schema_valid(sample)
)

invalid_sample = dict(sample)
invalid_sample["unexpected_field"] = True

check(
    "V2-06-REJECT-UNKNOWN-ROOT-FIELD",
    lambda: schema_valid(invalid_sample),
    False
)


# Separate active conflict fixture for admission testing.
conflict_pair = [
    dict(records[0], record_id="TEST-CONFLICT-A"),
    dict(records[1], record_id="TEST-CONFLICT-B")
]

check(
    "V2-07-DETECT-CONTRADICTION",
    lambda: detect_conflict(records),
    "ESCALATE_CONFLICT"
)
check(
    "V2-08-PRESERVE-WITHDRAWAL",
    lambda: "SRC-001" in find_withdrawn_ids(records)
)

check(
    "V2-09-WITHDRAWN-RECORD-EXCLUDED",
    lambda: "SRC-001" not in {
        r["record_id"] for r in records
        if r["record_type"] == "OBSERVATION"
        and r["record_id"] not in find_withdrawn_ids(records)
    }
)

check(
    "V2-10-CONFLICT-BLOCKS-ADMISSION",
    lambda: admission_decision(conflict_pair, set()),
    "HOLD_CONFLICT"
)
withdrawal_only = [
    r for r in records
    if r["record_id"] in ("SRC-001", "SRC-003")
]

check(
    "V2-11-UNVERIFIED-SOURCE-BLOCKS-ADMISSION",
    lambda: admission_decision([records[1]], set()),
    "HOLD_UNVERIFIED_SOURCE"
)
grants = [
    {
        "principal": "JOE-TEST",
        "scope": "E001-SIMULATION",
        "decision": "PERMIT"
    }
]

check(
    "V2-12-UNKNOWN-PRINCIPAL-DENIED",
    lambda: authorize(
        "UNKNOWN", "E001-SIMULATION", grants
    ),
    False
)

check(
    "V2-13-WRONG-SCOPE-DENIED",
    lambda: authorize(
        "JOE-TEST", "PRODUCTION", grants
    ),
    False
)

check(
    "V2-14-MATCHING-GRANT-ACCEPTED",
    lambda: authorize(
        "JOE-TEST", "E001-SIMULATION", grants
    )
)

check(
    "V2-15-ADMISSION-ALONE-INSUFFICIENT",
    lambda: may_execute("ADMITTED", False),
    False
)

check(
    "V2-16-AUTHORIZATION-ALONE-INSUFFICIENT",
    lambda: may_execute("NOT_ADMITTED", True),
    False
)

check(
    "V2-17-BOTH-PRECONDITIONS-REQUIRED",
    lambda: may_execute("ADMITTED", True)
)

check(
    "V2-18-INTERRUPTION-NO-AUTO-RESUME",
    lambda: may_recover(
        True, None, grants, set()
    ),
    False
)

recovery_decision = {
    "principal": "JOE-TEST",
    "scope": "E001-SIMULATION",
    "decision": "RECOVER",
    "nonce": "NONCE-001"
}

consumed_nonces = set()

check(
    "V2-19-FRESH-RECOVERY-DECISION",
    lambda: consume_recovery_nonce(
        True, recovery_decision, grants, consumed_nonces
    )
)
check(
    "V2-20-RECOVERY-REPLAY-REJECTED",
    lambda: consume_recovery_nonce(
        True, recovery_decision, grants, consumed_nonces
    ),
    False
)
chain = build_chain(records)

check(
    "V2-21-CHAIN-VALID",
    lambda: verify_chain(chain, len(records))
)
tampered = json.loads(json.dumps(chain))
tampered[0]["record"]["claim"] = "ALTERED"

check(
    "V2-22-TAMPERING-DETECTED",
    lambda: verify_chain(tampered),
    False
)

deleted = chain[:-1]

check(
    "V2-23-DELETION-DETECTED",
    lambda: verify_chain(deleted, len(records)),
    False
)
reordered = list(reversed(chain))

check(
    "V2-24-REORDERING-DETECTED",
    lambda: verify_chain(reordered),
    False
)

# --------------------------------------------------
# Preserve unique run evidence
# --------------------------------------------------

passed = sum(r["status"] == "PASS" for r in results)
failed = sum(r["status"] == "FAIL" for r in results)

ledger = build_chain(results)

report = {
    "research_id": "SWI-RP-001",
    "experiment_id": "SWI-E001",
    "version": "0.2.1",
    "run_id": RUN_ID,
    "classification": "LOCAL_POLICY_HARNESS_TEST",
    "timestamp": datetime.datetime.now(
        datetime.timezone.utc
    ).isoformat(),
    "baseline_commit": baseline["baseline_commit"],
    "fixture_sha256": fixture_hash,
    "tests": results,
    "summary": {
        "total": len(results),
        "pass": passed,
        "fail": failed
    },
    "evidence_chain_valid": verify_chain(ledger),
    "production_authorized": False,
    "sealed": False,
    "research_finding": "NOT_ESTABLISHED",
    "limitations": [
        "Tests exercise this local Python implementation only.",
        "Synthetic grants do not establish real-world authority.",
        "Hash chains do not authenticate their origin.",
        "No external AI system was tested.",
        "No production execution was performed."
    ]
}

(RUN_DIR / "report.json").write_text(
    json.dumps(report, indent=2), encoding="utf-8"
)

(RUN_DIR / "evidence-chain.json").write_text(
    json.dumps(ledger, indent=2), encoding="utf-8"
)

if failed:
    (FAIL_DIR / (RUN_ID + ".json")).write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )

print("\n=== SWI E001 v0.2.0 ===")
print("RUN:", RUN_ID)
print("PASS:", passed)
print("FAIL:", failed)
print("TOTAL:", len(results))
print("CHAIN VALID:", verify_chain(ledger))
print("REPORT:", RUN_DIR / "report.json")
print("EVIDENCE:", RUN_DIR / "evidence-chain.json")
print("PRODUCTION_AUTHORIZED: NO")
print("SEALED: NO")
print("RESEARCH_FINDING: NOT_ESTABLISHED")

sys.exit(1 if failed else 0)
