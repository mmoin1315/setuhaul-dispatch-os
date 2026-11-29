# Client Readout: SetuHaul Dispatch OS
**To:** Head of Operations & Warehouse Planner (Jaipur DC)  
**From:** Forward Deployed Engineering Team  

## 1. What We Built
We deployed **SetuHaul Dispatch OS**, a conversational exception service for drivers paired with a live dock control tower for coordinators. Drivers text naturally when delayed; the AI clarifies missing facts, checks real-time dock rules, and confirms valid slots—while a deterministic database layer guarantees **zero double-bookings** even during a 30-minute disruption spike.

## 2. Operating Policy & Guardrails
- **AI talks; code decides:** The AI assistant never invents availability, overrides weight/reefer limits, or promises a dock without a committed database transaction.
- **No silent overbooking:** Viewing a slot does not reserve it. Confirmations run inside atomic database locks so two drivers can never be promised the same bay.
- **Safe escalation:** When no compatible slot exists (such as a late reefer arriving during Dock D5 maintenance) or a start falls after 21:00 (`RULE005`), the system automatically creates a structured hand-off card in the **Human Escalation Queue**.

## 3. Data Risks Discovered in Your Current Snapshot
During our audit of the 4 August 2026 snapshot, we uncovered operational gaps that our new engine now blocks automatically:
- **Weight-limit mismatches:** Two active bookings (`SHP1014` on `D1`, `SHP1005` on `D3`) exceeded their assigned dock's 20-tonne limit.
- **Slot-length overruns:** Four standard bookings require 70–75 minutes of unloading inside 60-minute slots, causing cascading delays.
- **Silent escalation failures:** An escalation email (`OM004`) failed silently, and the Gurugram night-shift coordinator contact (`CON005`) has no email address.

## 4. Current Limits & Open Risks
- **No live GPS:** ETAs still rely on driver self-reporting; low-confidence ETAs are flagged for clarification.
- **Commercial penalties & safety:** Any dispute, penalty approval, or safety decision remains strictly with human coordinators.