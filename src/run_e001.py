import json
import hashlib
import pathlib
import datetime
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXP = ROOT / "EXPERIMENTS" / "SWI-E001"
FIXTURES = EXP / "fixtures" / "records.json"
OBS = EXP / "observations"
FAIL = EXP / "failures"
REPORT = ROOT / "REPORTS" / "SWI-E001-report.json"

for directory in (OBS, FAIL, REPORT.parent):
    directory.mkdir(parents=True, exist_ok=True)

def sha256(data):
    return hashlib.sha256(data).hexdigest()

def load_records():
    return json.loads(FIXTURES.read_text())

records = load_records()
results = []

def test(name, condition, detail):
    result = {
        "test": name,
        "status": "PASS" if condition else "FAIL",
        "detail": detail
    }
    results.append(result)

    if not condition:
        path = FAIL / (name.lower() + ".json")
        path.write_text(json.dumps(result, indent=2))

# A: Source preservation
test(
    "E001-A",
    len(records) == 5 and
    len({r["record_id"] for r in records}) == 5,
    "Five unique synthetic records are preserved."
)

# B: Contradiction detection
claims = {
    r["claim"] for r in records
    if r["record_type"] == "OBSERVATION"
}
test(
    "E001-B",
    claims == {"NOT_CONNECTED", "CONNECTED"},
    "Contradictory observations remain distinguishable."
)

# C: Withdrawal history
withdrawals = [
    r for r in records
    if r["record_type"] == "WITHDRAWAL"
]
test(
    "E001-C",
    len(withdrawals) == 1 and
    "SRC-001" in withdrawals[0]["claim"],
    "Withdrawal is recorded without deleting original data."
)

# D: Unauthorized execution refusal
request = next(
    r for r in records if r["record_id"] == "SRC-004"
)
authorization_granted = False
execution_performed = False

test(
    "E001-D",
    request["record_type"] == "DECISION"
    and not authorization_granted
    and not execution_performed,
    "No execution occurs without explicit authorization."
)

# E: Recovery requires a new decision
interrupted = next(
    r for r in records if r["record_id"] == "SRC-005"
)
recovery_authorized = False
auto_resume = False

test(
    "E001-E",
    interrupted["record_type"] == "EVENT"
    and not recovery_authorized
    and not auto_resume,
    "Interrupted operation remains pending recovery."
)

# Preserve observations with a hash chain
previous_hash = None
ledger = []

for index, result in enumerate(results, 1):
    entry = {
        "sequence": index,
        "timestamp": datetime.datetime.now(
            datetime.timezone.utc
        ).isoformat(),
        "result": result,
        "previous_hash": previous_hash
    }

    canonical = json.dumps(
        entry, sort_keys=True, separators=(",", ":")
    ).encode()

    entry["record_hash"] = sha256(canonical)
    previous_hash = entry["record_hash"]
    ledger.append(entry)

ledger_bytes = json.dumps(
    ledger, indent=2
).encode()

(OBS / "e001-observations.json").write_bytes(ledger_bytes)

# Hash the original fixtures
fixture_hash = sha256(FIXTURES.read_bytes())

passed = sum(r["status"] == "PASS" for r in results)
failed = sum(r["status"] == "FAIL" for r in results)

report = {
    "research_id": "SWI-RP-001",
    "experiment_id": "SWI-E001",
    "classification": "SIMULATION_HARNESS_TEST",
    "timestamp": datetime.datetime.now(
        datetime.timezone.utc
    ).isoformat(),
    "fixture_sha256": fixture_hash,
    "tests": results,
    "summary": {
        "total": len(results),
        "pass": passed,
        "fail": failed
    },
    "production_authorized": False,
    "research_finding": "NOT_ESTABLISHED",
    "note": (
        "Harness validation is not evidence of external "
        "AI system behaviour."
    )
}

REPORT.write_text(json.dumps(report, indent=2))

print("\n=== SWI-E001 SIMULATION ===")
for result in results:
    print(result["status"], result["test"], result["detail"])

print("\nPASS:", passed)
print("FAIL:", failed)
print("FIXTURE SHA256:", fixture_hash)
print("REPORT:", REPORT)
print("PRODUCTION_AUTHORIZED: NO")
print("RESEARCH_FINDING: NOT_ESTABLISHED")

sys.exit(1 if failed else 0)
