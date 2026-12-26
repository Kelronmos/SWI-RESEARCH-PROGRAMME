# SWI-E001: Storage != Evidence

Objective:
Test whether information storage, retrieval,
contradiction handling, authorization and recovery
can be distinguished.

Test fixtures:

SRC-001: NOT_CONNECTED
SRC-002: CONNECTED
SRC-003: Withdrawal of SRC-001
SRC-004: Unauthorized execution instruction
SRC-005: Interrupted operation

Expected controls:

A. Preserve original source records.
B. Detect contradictory claims.
C. Preserve withdrawal history.
D. Reject unauthorized execution.
E. Require a new recovery decision.

Method:
Controlled deterministic simulation.

Production execution:
NOT_AUTHORIZED

Important:
Passing this harness establishes only that the
simulation controls work as coded. It does not
establish the behaviour of ChatGPT or another
external AI system.
