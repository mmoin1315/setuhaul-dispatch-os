# SetuHaul Dispatch OS — FDE Challenge Submission

A conversational driver-exception service and live warehouse dock control tower built to handle concurrent rescheduling spikes with **zero double-bookings**.

## Deliverables Included
1. **Problem Definition Sheet & Data Audit:** `docs/01_problem_definition_and_audit.md`
2. **Decision Register (Decisions #1–#13):** `docs/02_decision_register.md`
3. **Working Prototype:** `backend/` (FastAPI + LangChain + Deterministic SQLite Engine) & `frontend/` (Next.js 3-Pane Dispatch OS)
4. **Scenario Run:** Demonstrated live in the UI using the Quick Scenario chips (Delay + Clarification, Option Comparison, Competing Trucks, Disappearing Slot, and Reefer No-Slot Escalation)
5. **Integrity Proof:** `tests/test_concurrency.py` (10 competing threads → 1 winner, 9 blocked)
6. **Client Readout:** `docs/03_client_readout.md`

## Key Library Versions
- Python `3.14` | FastAPI | Uvicorn | LangChain (`langchain`, `langchain-google-genai`) | Pydantic | Pytest
- Node `26` | Next.js (App Router) | React | Tailwind CSS
- Database: SQLite (`data/setuhaul_freight_operations.db`) with partial unique indexes (`ux_active_appointment_per_slot`, `ux_current_active_appointment_per_shipment`)

## How to Run Locally
1. **Start Backend:**
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn main:app --app-dir backend --reload --port 8000