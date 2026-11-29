import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "setuhaul_freight_operations.db"
IST = timezone(timedelta(hours=5, minutes=30))

# Simulated "now" matching the operational snapshot date (4 Aug 2026)
def now_ist() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def init_extra_tables():
    """Creates helper tables for Soft Holds (TTL) and Human Escalations."""
    conn = get_conn()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS slot_holds (
                hold_id TEXT PRIMARY KEY,
                slot_id TEXT NOT NULL UNIQUE,
                shipment_id TEXT NOT NULL,
                driver_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS escalations (
                escalation_id TEXT PRIMARY KEY,
                shipment_id TEXT,
                driver_id TEXT NOT NULL,
                reason_code TEXT NOT NULL,
                summary TEXT NOT NULL,
                recommended_action TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'OPEN',
                created_at TEXT NOT NULL
            )
        """)
    finally:
        conn.close()


def cleanup_expired_holds(conn: sqlite3.Connection):
    conn.execute("DELETE FROM slot_holds WHERE expires_at <= ?", (now_ist(),))


def get_driver_shipments(driver_id: str) -> list[dict]:
    """Look up all shipments assigned to a driver."""
    conn = get_conn()
    try:
        rows = conn.execute("""
            SELECT s.shipment_id, s.order_reference, s.destination_facility_id,
                   s.customer_name, s.product_category, s.load_weight_kg,
                   s.required_dock_type, s.temperature_control_required,
                   s.priority_code, s.expected_unload_min, s.current_status,
                   le.effective_eta_ts, le.eta_confidence,
                   ap.appointment_id, ap.appointment_status,
                   sl.slot_id, sl.slot_start_ts, sl.slot_end_ts, d.dock_code
            FROM shipments s
            JOIN v_latest_eta le ON le.shipment_id = s.shipment_id
            LEFT JOIN appointments ap
                ON ap.shipment_id = s.shipment_id
               AND ap.is_current = 1
               AND ap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
            LEFT JOIN appointment_slots sl ON sl.slot_id = ap.slot_id
            LEFT JOIN docks d ON d.dock_id = sl.dock_id
            WHERE s.driver_id = ?
            ORDER BY s.original_eta_ts
        """, (driver_id,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def find_feasible_slots(shipment_id: str, earliest_eta_ts: str, latest_finish_ts: str | None = None) -> dict:
    """
    Deterministic feasibility check:
    - Dock type & refrigeration compatibility
    - Weight limit (load_weight_kg <= max_vehicle_weight_kg)
    - No overlapping dock breakdowns / maintenance
    - Not occupied by an active appointment or another driver's soft hold
    - Flags RULE005 (>= 21:00 requires manual approval)
    """
    conn = get_conn()
    try:
        cleanup_expired_holds(conn)
        shp = conn.execute("SELECT * FROM shipments WHERE shipment_id = ?", (shipment_id,)).fetchone()
        if not shp:
            return {"error": f"Shipment {shipment_id} not found."}

        if shp["current_status"] in ("COMPLETED", "CANCELLED"):
            return {"error": f"Shipment {shipment_id} is {shp['current_status']} and cannot be rescheduled."}

        rows = conn.execute("""
            SELECT v.slot_id, v.facility_id, v.dock_code, v.dock_type,
                   v.supports_refrigerated, v.max_vehicle_weight_kg,
                   v.slot_start_ts, v.slot_end_ts,
                   h.shipment_id AS held_by_shipment
            FROM v_slot_availability v
            LEFT JOIN slot_holds h ON h.slot_id = v.slot_id
            WHERE v.facility_id = ?
              AND v.availability_status = 'AVAILABLE'
              AND v.slot_start_ts >= ?
            ORDER BY v.slot_start_ts ASC, v.dock_code ASC
        """, (shp["destination_facility_id"], earliest_eta_ts)).fetchall()

        # Fetch active dock breakdowns/maintenance for this facility
        events = conn.execute("""
            SELECT d.dock_code, e.event_type, e.event_start_ts, e.event_end_ts, e.reason
            FROM dock_status_events e
            JOIN docks d ON d.dock_id = e.dock_id
            WHERE d.facility_id = ?
              AND e.event_type IN ('BREAKDOWN', 'MAINTENANCE', 'MANUAL_BLOCK')
        """, (shp["destination_facility_id"],)).fetchall()

        feasible = []
        for r in rows:
            # 1. Skip if held by another shipment
            if r["held_by_shipment"] and r["held_by_shipment"] != shipment_id:
                continue
            # 2. Latest finish constraint
            if latest_finish_ts and r["slot_end_ts"] > latest_finish_ts:
                continue
            # 3. Refrigeration & dock type compatibility
            if shp["temperature_control_required"] == 1 and r["supports_refrigerated"] != 1:
                continue
            if shp["required_dock_type"] != "ANY" and r["dock_type"] != shp["required_dock_type"]:
                continue
            # 4. Weight limit check
            if shp["load_weight_kg"] > r["max_vehicle_weight_kg"]:
                continue
            # 5. Dock breakdown / maintenance overlap check
            blocked_by_event = any(
                ev["dock_code"] == r["dock_code"]
                and r["slot_start_ts"] < (ev["event_end_ts"] or "9999")
                and r["slot_end_ts"] > ev["event_start_ts"]
                for ev in events
            )
            if blocked_by_event:
                continue

            # 6. Check RULE005 (after 21:00 requires manual approval)
            start_hhmm = r["slot_start_ts"][11:16]
            requires_manual_approval = (shp["destination_facility_id"] == "FAC-JAI-01" and start_hhmm >= "21:00")

            feasible.append({
                "slot_id": r["slot_id"],
                "dock_code": r["dock_code"],
                "dock_type": r["dock_type"],
                "slot_start_ts": r["slot_start_ts"],
                "slot_end_ts": r["slot_end_ts"],
                "max_vehicle_weight_kg": r["max_vehicle_weight_kg"],
                "requires_manual_approval": requires_manual_approval,
            })

        return {
            "shipment_id": shipment_id,
            "facility_id": shp["destination_facility_id"],
            "feasible_count": len(feasible),
            "slots": feasible[:6],  # Return top 6 earliest feasible options
        }
    finally:
        conn.close()


def hold_slot(shipment_id: str, driver_id: str, slot_id: str, ttl_minutes: int = 5) -> dict:
    """Atomically places a short-lived Soft Hold on a slot while the driver confirms."""
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cleanup_expired_holds(conn)

        # Check if slot is already booked
        booked = conn.execute("""
            SELECT appointment_id FROM appointments
            WHERE slot_id = ? AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
        """, (slot_id,)).fetchone()
        if booked:
            conn.execute("ROLLBACK")
            return {"ok": False, "reason": "SLOT_ALREADY_BOOKED", "message": "This slot was just booked by another truck."}

        # Check if held by someone else
        held = conn.execute("SELECT shipment_id FROM slot_holds WHERE slot_id = ?", (slot_id,)).fetchone()
        if held and held["shipment_id"] != shipment_id:
            conn.execute("ROLLBACK")
            return {"ok": False, "reason": "SLOT_HELD_BY_OTHER", "message": "Another driver is currently confirming this slot."}

        # Release any previous hold by this shipment
        conn.execute("DELETE FROM slot_holds WHERE shipment_id = ?", (shipment_id,))

        created = now_ist()
        expires = (datetime.now(IST) + timedelta(minutes=ttl_minutes)).isoformat(timespec="seconds")
        hold_id = f"HLD-{uuid.uuid4().hex[:6].upper()}"
        conn.execute("""
            INSERT INTO slot_holds (hold_id, slot_id, shipment_id, driver_id, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (hold_id, slot_id, shipment_id, driver_id, created, expires))
        conn.execute("COMMIT")
        return {"ok": True, "hold_id": hold_id, "slot_id": slot_id, "expires_at": expires}
    except Exception as e:
        conn.execute("ROLLBACK")
        return {"ok": False, "reason": "ERROR", "message": str(e)}
    finally:
        conn.close()


def confirm_slot(shipment_id: str, driver_id: str, slot_id: str) -> dict:
    """
    Atomically confirms a slot booking.
    Protected by BEGIN IMMEDIATE + SQLite partial unique index ux_active_appointment_per_slot.
    """
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cleanup_expired_holds(conn)

        # Verify slot is still open and not held by someone else
        held = conn.execute("SELECT shipment_id FROM slot_holds WHERE slot_id = ?", (slot_id,)).fetchone()
        if held and held["shipment_id"] != shipment_id:
            conn.execute("ROLLBACK")
            return {"ok": False, "reason": "SLOT_HELD_BY_OTHER", "message": "Slot is currently held by another driver."}

        # Cancel any existing active appointment for this shipment
        old = conn.execute("""
            SELECT appointment_id FROM appointments
            WHERE shipment_id = ? AND is_current = 1
              AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED')
        """, (shipment_id,)).fetchone()

        ts = now_ist()
        old_id = old["appointment_id"] if old else None
        if old_id:
            conn.execute("""
                UPDATE appointments
                SET appointment_status = 'CANCELLED', is_current = 0,
                    cancelled_at = ?, cancellation_reason = 'Rescheduled via driver chat', updated_at = ?
                WHERE appointment_id = ?
            """, (ts, ts, old_id))

        new_apt_id = f"APT-{uuid.uuid4().hex[:6].upper()}"
        try:
            conn.execute("""
                INSERT INTO appointments (
                    appointment_id, shipment_id, slot_id, appointment_status,
                    booking_source, is_current, booked_at, confirmed_at,
                    replaced_appointment_id, updated_at
                ) VALUES (?, ?, ?, 'CONFIRMED', 'DRIVER_CHAT', 1, ?, ?, ?, ?)
            """, (new_apt_id, shipment_id, slot_id, ts, ts, old_id, ts))
        except sqlite3.IntegrityError:
            conn.execute("ROLLBACK")
            return {"ok": False, "reason": "DOUBLE_BOOKING_PREVENTED", "message": "Slot was just taken by another truck."}

        conn.execute("DELETE FROM slot_holds WHERE shipment_id = ?", (shipment_id,))
        conn.execute("COMMIT")
        return {"ok": True, "appointment_id": new_apt_id, "slot_id": slot_id, "status": "CONFIRMED"}
    except Exception as e:
        conn.execute("ROLLBACK")
        return {"ok": False, "reason": "ERROR", "message": str(e)}
    finally:
        conn.close()


def escalate_case(shipment_id: str | None, driver_id: str, reason_code: str, summary: str, recommended_action: str) -> dict:
    """Creates a structured human hand-off record in the escalation queue."""
    conn = get_conn()
    try:
        esc_id = f"ESC-{uuid.uuid4().hex[:6].upper()}"
        conn.execute("""
            INSERT INTO escalations (escalation_id, shipment_id, driver_id, reason_code, summary, recommended_action, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'OPEN', ?)
        """, (esc_id, shipment_id, driver_id, reason_code, summary, recommended_action, now_ist()))
        return {"ok": True, "escalation_id": esc_id, "status": "ESCALATED"}
    finally:
        conn.close()


if __name__ == "__main__":
    init_extra_tables()
    print("✅ Extra tables ready!")
    res = find_feasible_slots("SHP1006", "2026-08-04T12:00:00+05:30")
    print(f"✅ Found {res['feasible_count']} feasible slots for SHP1006 after 12:00.")
    res_reefer = find_feasible_slots("SHP1015", "2026-08-04T18:30:00+05:30")
    print(f"✅ Found {res_reefer['feasible_count']} feasible slots for SHP1015 (Reefer after 18:30 - should be 0!).")