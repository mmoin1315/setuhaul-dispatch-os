import concurrent.futures
import sqlite3
import sys
from pathlib import Path

# Allow importing backend/engine.py
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import engine  # noqa: E402


def test_zero_double_booking_under_concurrency():
    """
    Integrity Proof (Deliverable #5):
    Fires 10 simultaneous confirmation requests for the exact same open slot.
    Asserts that EXACTLY 1 succeeds and 9 are cleanly blocked by the database
    transaction + partial unique index (ux_active_appointment_per_slot).
    """
    engine.init_extra_tables()

    # Find an open standard slot at Jaipur DC to test on
    conn = engine.get_conn()
    try:
        row = conn.execute("""
            SELECT slot_id FROM v_slot_availability
            WHERE facility_id = 'FAC-JAI-01'
              AND dock_type = 'STANDARD'
              AND availability_status = 'AVAILABLE'
              AND slot_start_ts >= '2026-08-04T16:00:00+05:30'
            ORDER BY slot_start_ts ASC
            LIMIT 1
        """).fetchone()
    finally:
        conn.close()

    assert row is not None, "No open slot available for concurrency test."
    target_slot = row["slot_id"]

    # 10 competing shipments trying to grab the exact same slot at the same millisecond
    contenders = [
        ("SHP1006", "DRV006"),
        ("SHP1012", "DRV012"),
        ("SHP1013", "DRV013"),
        ("SHP1014", "DRV014"),
        ("SHP1017", "DRV017"),
        ("SHP1003", "DRV003"),
        ("SHP1004", "DRV004"),
        ("SHP1007", "DRV007"),
        ("SHP1009", "DRV009"),
        ("SHP1020", "DRV004"),
    ]

    def attempt_booking(pair):
        shp_id, drv_id = pair
        return engine.confirm_slot(shp_id, drv_id, target_slot)

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
        results = list(executor.map(attempt_booking, contenders))

    winners = [r for r in results if r.get("ok") is True]
    blocked = [r for r in results if r.get("ok") is False]

    print(f"\nTarget Slot: {target_slot}")
    print(f"Total competing requests: {len(contenders)}")
    print(f"Winners: {len(winners)} | Blocked: {len(blocked)}")

    # 1. Exactly ONE driver wins
    assert len(winners) == 1, f"Expected 1 winner, got {len(winners)}"
    assert len(blocked) == 9, f"Expected 9 blocked, got {len(blocked)}"

    # 2. Verify directly in SQLite that only 1 active appointment exists for this slot
    conn = engine.get_conn()
    try:
        count = conn.execute("""
            SELECT COUNT(*) AS cnt FROM appointments
            WHERE slot_id = ?
              AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
        """, (target_slot,)).fetchone()["cnt"]
    finally:
        conn.close()

    assert count == 1, f"Database integrity violated! Found {count} active bookings on {target_slot}."