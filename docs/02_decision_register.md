# SetuHaul Logistics — FDE Decision Register (Decisions #1–#13)

## UNDERSTAND
1. **Required inputs before showing options:** Driver identity (`driver_id`), resolved `shipment_id`, revised `earliest_eta_ts` (arrival time, not repair duration), and optional `latest_finish_ts` (e.g., downstream pickup constraint like `DRV012`). *Evidence:* Tested on `THR001`, `THR002`, and `THR003`.
2. **Linking conversation to driver, shipment & appointment:** The agent always calls `lookup_driver_shipments(driver_id)` first. If >1 active shipment exists (e.g., `DRV004` with `SHP1004` & `SHP1020`, or `DRV006` with `SHP1006` & `SHP1021`), the agent asks the driver to disambiguate before calling any slot tool.
3. **Setting revised ETA & confidence:** Explicit clock times (e.g., "reaching 11:20") are treated as `HIGH` confidence. Vague statements (e.g., "late by one hour" in `THR003` or ranges in `THR011`) are flagged `LOW` confidence; the agent asks one clarifying question before booking.

## DECIDE
4. **Slot feasibility rules (Deterministic Engine):** A slot is feasible ONLY if: (a) `slot_status = 'OPEN'`, (b) no active appointment or other driver's soft hold exists, (c) `dock_type` and `supports_refrigerated` match the shipment, (d) `load_weight_kg <= max_vehicle_weight_kg` (prevents `SHP1014`/`SHP1005` violations), (e) no overlapping `BREAKDOWN`/`MAINTENANCE` in `dock_status_events`, and (f) `slot_start_ts >= earliest_eta_ts`. Slots starting `>= 21:00` at Jaipur DC are flagged `requires_manual_approval = True` (`RULE005`).
5. **What "available" means while another driver is deciding:** Viewing options does NOT lock capacity. Only an explicit `SOFT_HOLD` (5-minute TTL in `slot_holds`) temporarily hides a slot from other drivers while one driver confirms.

## COMMIT
6. **State transitions:** `OPEN` (visible to all) → `SOFT_HOLD` (5-min TTL via `place_slot_hold`, auto-expires if unconfirmed) → `CONFIRMED` (atomic write via `confirm_slot_booking`, cancels prior active appointment in the same transaction) → `CANCELLED` / `COMPLETED`. The driver only sees "Confirmed" after the SQLite transaction commits.
7. **Ordering simultaneous requests:** Under strict concurrency, first-commit-wins at the database lock (`BEGIN IMMEDIATE`), while the scheduling layer prioritizes `CRITICAL` > `HIGH` > `NORMAL` > `LOW` when recommending slots.
8. **Facility schedule recalculation (Optional):** In-progress unloads (`SHP1002` in `D2`) are strictly fixed and never displaced. Early arrivals (`SHP1003`) do not displace confirmed or higher-priority trucks.
9. **Stale options, cancellations, duplicates & retries:** Every confirmation re-checks live DB state inside `BEGIN IMMEDIATE`. Cancelled shipments (`SHP1019`) are blocked from rescheduling. Duplicate retries (`THR009`/`MSG015` matching `dedupe_key`) are idempotent and do not spawn duplicate bookings.

## FAIL SAFELY
10. **No feasible slot exists:** The agent never invents capacity. When `find_feasible_slots` returns `0` slots (e.g., `SHP1015` Reefer after 18:30 during `D5` maintenance), the agent immediately calls `escalate_to_human` and informs the driver.
11. **Refusal messaging:** Refusals state the exact operational reason in plain words (e.g., *"Dock D5 is under planned refrigeration maintenance from 18:00"* or *"That 14:00 slot was just taken by another truck—here are the next 2 open options"*).
12. **Human approval / takeover triggers:** (a) Zero feasible slots, (b) starts `>= 21:00` (`RULE005`), (c) safety/breakdown disputes, (d) commercial penalties or customer SLA overrides, (e) contradictory data.

## PROVE
13. **Zero double-booking proof:** Verified by `tests/test_concurrency.py` (10 simultaneous threads targeting 1 open slot → 1 winner, 9 cleanly blocked, `COUNT(*) = 1` in SQLite) and live via the **Simulate Race Condition** button in SetuHaul Dispatch OS.