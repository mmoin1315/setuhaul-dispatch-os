import os
import json
from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.tools import tool
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage, ToolMessage

import engine

load_dotenv()

@tool
def lookup_driver_shipments(driver_id: str) -> str:
    """Look up all shipments and current appointments assigned to a driver_id (e.g. 'DRV006')."""
    data = engine.get_driver_shipments(driver_id)
    return json.dumps(data, indent=2)

@tool
def search_feasible_slots(shipment_id: str, earliest_eta_ts: str, latest_finish_ts: str = "") -> str:
    """
    Search for compatible, open dock slots for a shipment after earliest_eta_ts.
    earliest_eta_ts must be ISO format like '2026-08-04T12:00:00+05:30'.
    latest_finish_ts is optional ISO format if the driver must leave by a certain time.
    """
    latest = latest_finish_ts if latest_finish_ts.strip() else None
    data = engine.find_feasible_slots(shipment_id, earliest_eta_ts, latest)
    return json.dumps(data, indent=2)

@tool
def place_slot_hold(shipment_id: str, driver_id: str, slot_id: str) -> str:
    """Place a temporary 5-minute soft hold on a slot while the driver decides to confirm."""
    data = engine.hold_slot(shipment_id, driver_id, slot_id, ttl_minutes=5)
    return json.dumps(data, indent=2)

@tool
def confirm_slot_booking(shipment_id: str, driver_id: str, slot_id: str) -> str:
    """Confirm and lock a slot booking ONLY after the driver explicitly agrees to book it."""
    data = engine.confirm_slot(shipment_id, driver_id, slot_id)
    return json.dumps(data, indent=2)

@tool
def escalate_to_human(shipment_id: str, driver_id: str, reason_code: str, summary: str, recommended_action: str) -> str:
    """
    Escalate a case to a human operations coordinator when no feasible slot exists,
    data is contradictory, or manual approval is required (e.g. after 21:00).
    """
    shp = shipment_id if shipment_id.strip() else None
    data = engine.escalate_case(shp, driver_id, reason_code, summary, recommended_action)
    return json.dumps(data, indent=2)

TOOLS = [
    lookup_driver_shipments,
    search_feasible_slots,
    place_slot_hold,
    confirm_slot_booking,
    escalate_to_human,
]
TOOL_MAP = {t.name: t for t in TOOLS}

SYSTEM_PROMPT = """You are SetuHaul's Dispatch Assistant helping truck drivers in India reschedule warehouse dock appointments on 2026-08-04 (IST, +05:30).

STRICT OPERATIONAL RULES:
1. ALWAYS call `lookup_driver_shipments` first to know the driver's real shipment(s), current appointment, weight, and dock type. Never ask the driver for info already in the database.
2. If the driver has MORE THAN ONE active shipment today and didn't specify which one, ask them to clarify which order/shipment they mean before checking slots.
3. If the driver's delay message is vague (e.g., "late by 1 hour" without a clear arrival time, or unclear if a time is gate-out vs unload-start), ask ONE short, polite clarifying question before booking.
4. NEVER invent dock availability or promise a slot without calling `search_feasible_slots`.
5. Showing options is NOT booking. Only call `confirm_slot_booking` when the driver explicitly confirms they want a specific slot.
6. If `search_feasible_slots` returns 0 feasible slots (e.g., Reefer dock under maintenance), DO NOT invent an option. Immediately call `escalate_to_human` and explain clearly to the driver that operations will review it.
7. Keep replies concise, clear, and easy to read on a phone screen inside a truck cab. Format times nicely (e.g. 12:00–13:00 on Dock D4).
"""

SESSIONS: dict[str, list] = {}


def get_llm():
    api_key = os.getenv("GOOGLE_API_KEY")
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=api_key,
        temperature=0.1,
    ).bind_tools(TOOLS)


def chat_with_driver(session_id: str, driver_id: str, message: str) -> dict:
    """Runs one turn of the driver conversation and returns the reply + FDE X-Ray trace."""
    if session_id not in SESSIONS:
        SESSIONS[session_id] = [SystemMessage(content=SYSTEM_PROMPT)]

    history = SESSIONS[session_id]
    history.append(HumanMessage(content=f"[Driver ID: {driver_id}] {message}"))

    llm = get_llm()
    tool_trace = []
    offered_slots = []

    for _ in range(6):
        ai_msg = llm.invoke(history)
        history.append(ai_msg)

        if not ai_msg.tool_calls:
            return {
                "reply": ai_msg.content,
                "tool_trace": tool_trace,
                "offered_slots": offered_slots,
            }

        for tc in ai_msg.tool_calls:
            tool_name = tc["name"]
            tool_args = tc["args"]
            tool_fn = TOOL_MAP.get(tool_name)
            if not tool_fn:
                result_str = json.dumps({"error": f"Unknown tool {tool_name}"})
            else:
                result_str = tool_fn.invoke(tool_args)

            if tool_name == "search_feasible_slots":
                try:
                    parsed = json.loads(result_str)
                    if "slots" in parsed:
                        offered_slots = parsed["slots"]
                except Exception:
                    pass

            tool_trace.append({
                "tool": tool_name,
                "args": tool_args,
                "result": json.loads(result_str) if result_str.startswith("{") or result_str.startswith("[") else result_str,
            })
            history.append(ToolMessage(content=result_str, tool_call_id=tc["id"]))

    return {
        "reply": "I hit a snag checking the schedule. Let me hand this over to an operations coordinator.",
        "tool_trace": tool_trace,
        "offered_slots": offered_slots,
    }


if __name__ == "__main__":
    engine.init_extra_tables()
    print("🤖 Testing AI Assistant with Driver DRV006 (SHP1006)...")
    out = chat_with_driver("test-1", "DRV006", "Traffic after Shahpura. Reaching around 11:20. Any slot after 12?")
    print("\n--- DRIVER SEES ---")
    print(out["reply"])
    print("\n--- FDE X-RAY (TOOLS CALLED) ---")
    for t in out["tool_trace"]:
        print(f"🔧 {t['tool']}({t['args']})")