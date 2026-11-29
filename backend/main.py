import concurrent.futures
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import engine
import agent

app = FastAPI(title="SetuHaul Dispatch OS API")

# Allow our Next.js frontend to talk to this backend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

engine.init_extra_tables()


def extract_clean_text(content) -> str:
    """Unwraps Gemini structured content blocks into a clean string."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(item.get("text", ""))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts).strip()
    return str(content)


class ChatRequest(BaseModel):
    session_id: str
    driver_id: str
    message: str


class SlotActionRequest(BaseModel):
    shipment_id: str
    driver_id: str
    slot_id: str


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "SetuHaul Dispatch OS"}


@app.get("/api/drivers")
def list_drivers():
    """Returns drivers and their active shipments for the quick-switcher."""
    conn = engine.get_conn()
    try:
        rows = conn.execute("""
            SELECT d.driver_id, d.driver_name, d.phone,
                   GROUP_CONCAT(s.shipment_id || ' (' || s.priority_code || ', ' || s.required_dock_type || ')', ' | ') AS shipments
            FROM drivers d
            JOIN shipments s ON s.driver_id = d.driver_id
            WHERE s.destination_facility_id = 'FAC-JAI-01'
            GROUP BY d.driver_id
            ORDER BY d.driver_id
        """).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.get("/api/gantt/{facility_id}")
def get_gantt(facility_id: str = "FAC-JAI-01"):
    """Returns all docks, slots, active bookings, soft holds, and breakdowns for the Live Gantt."""
    conn = engine.get_conn()
    try:
        engine.cleanup_expired_holds(conn)
        docks = conn.execute(
            "SELECT dock_id, dock_code, dock_type, max_vehicle_weight_kg FROM docks WHERE facility_id = ? ORDER BY dock_code",
            (facility_id,),
        ).fetchall()

        slots = conn.execute("""
            SELECT sl.slot_id, sl.dock_id, d.dock_code, sl.slot_start_ts, sl.slot_end_ts,
                   sl.slot_status, sl.block_reason,
                   a.appointment_id, a.shipment_id, a.appointment_status,
                   h.hold_id, h.shipment_id AS held_shipment_id, h.expires_at AS hold_expires_at
            FROM appointment_slots sl
            JOIN docks d ON d.dock_id = sl.dock_id
            LEFT JOIN appointments a
                ON a.slot_id = sl.slot_id
               AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS','COMPLETED')
            LEFT JOIN slot_holds h ON h.slot_id = sl.slot_id
            WHERE sl.facility_id = ?
            ORDER BY d.dock_code, sl.slot_start_ts
        """, (facility_id,)).fetchall()

        events = conn.execute("""
            SELECT e.dock_event_id, d.dock_code, e.event_type, e.event_start_ts, e.event_end_ts, e.reason
            FROM dock_status_events e
            JOIN docks d ON d.dock_id = e.dock_id
            WHERE d.facility_id = ?
        """, (facility_id,)).fetchall()

        return {
            "facility_id": facility_id,
            "docks": [dict(d) for d in docks],
            "slots": [dict(s) for s in slots],
            "events": [dict(e) for e in events],
        }
    finally:
        conn.close()


@app.get("/api/escalations")
def get_escalations():
    """Returns all human escalation hand-off cards."""
    conn = engine.get_conn()
    try:
        rows = conn.execute("SELECT * FROM escalations ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.post("/api/chat")
def post_chat(req: ChatRequest):
    """Sends a driver message to the LangChain agent and returns reply + FDE X-Ray trace."""
    result = agent.chat_with_driver(req.session_id, req.driver_id, req.message)
    result["reply"] = extract_clean_text(result["reply"])
    return result


@app.post("/api/slots/confirm")
def post_confirm_slot(req: SlotActionRequest):
    """Direct 1-click confirmation from an interactive Option Card."""
    return engine.confirm_slot(req.shipment_id, req.driver_id, req.slot_id)


@app.post("/api/simulate-race")
def simulate_race():
    """
    Fires 5 simultaneous confirmation requests for the exact same open slot
    to prove 0 double-bookings under concurrency.
    """
    conn = engine.get_conn()
    try:
        # Pick the first available STANDARD slot at Jaipur DC after 14:00
        open_slot = conn.execute("""
            SELECT slot_id, dock_code, slot_start_ts
            FROM v_slot_availability
            WHERE facility_id = 'FAC-JAI-01'
              AND dock_type = 'STANDARD'
              AND availability_status = 'AVAILABLE'
              AND slot_start_ts >= '2026-08-04T14:00:00+05:30'
            ORDER BY slot_start_ts ASC
            LIMIT 1
        """).fetchone()
    finally:
        conn.close()

    if not open_slot:
        return {"error": "No open standard slot left to test!"}

    target_slot = open_slot["slot_id"]
    contenders = [
        ("SHP1006", "DRV006"),
        ("SHP1012", "DRV012"),
        ("SHP1013", "DRV013"),
        ("SHP1014", "DRV014"),
        ("SHP1017", "DRV017"),
    ]

    def try_book(pair):
        shp_id, drv_id = pair
        res = engine.confirm_slot(shp_id, drv_id, target_slot)
        return {"shipment_id": shp_id, "driver_id": drv_id, **res}

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        results = list(ex.map(try_book, contenders))

    winners = [r for r in results if r.get("ok")]
    losers = [r for r in results if not r.get("ok")]

    return {
        "target_slot": target_slot,
        "dock_code": open_slot["dock_code"],
        "slot_start_ts": open_slot["slot_start_ts"],
        "total_requests": len(contenders),
        "winners_count": len(winners),
        "blocked_count": len(losers),
        "integrity_passed": len(winners) == 1,
        "details": results,
    }