# SetuHaul Logistics — Problem Definition Sheet & Data Audit

## 1. Facts vs. Estimates vs. Assumptions vs. Unknowns

### Verified Facts (System of Record)
- Operational snapshot is **4 August 2026 (`+05:30`, Asia/Kolkata)** across 2 facilities (`FAC-JAI-01`, `FAC-GGN-01`), 9 docks, 106 appointment slots, and 21 shipments.
- Database partial unique indexes (`ux_active_appointment_per_slot` and `ux_current_active_appointment_per_shipment`) prevent two active bookings on one slot or two active bookings for one shipment.
- Facility rules enforce strict dock compatibility: temperature-controlled loads must use `D5` (`RULE003`), loads > 25,000 kg must use heavy dock `D6` (`RULE004`), and no new unloads may start after `21:00` without manual approval (`RULE005`).

### Estimates (Uncertain / Non-Authoritative)
- **0 live GPS feeds exist**—all ETAs come from the original plan or driver chat declarations, some explicitly flagged `LOW` confidence (`ETA008` for `SHP1013`, `ETA012` for `SHP1017`).
- `expected_unload_min` is an estimate (e.g., `SHP1002` is currently overrunning its 60-minute slot on `D2`).

### Assumptions
- A driver's declared ETA is treated as gate-arrival time, not dock-in time.
- Pending warehouse confirmations (`PENDING_CONFIRMATION`) hold capacity until confirmed, rejected, or expired by our TTL policy.

### Unknowns (What the Snapshot Cannot Tell Us)
- Downstream commercial penalty amounts for missed customer SLAs.
- Whether `D3`'s hydraulic leveller repair will actually finish at `13:00` (`DEVT001`).
- Drivers' downstream pickup commitments unless they explicitly mention them in chat (e.g., `DRV012` needing to leave by `13:30`).

---

## 2. Proven Data Issues & Audit Queries

### Issue 1: Weight Limit Violations in Active Bookings
`SHP1014` (21,000 kg) is pending on `D1` (max 20,000 kg), and `SHP1005` (20,500 kg) is confirmed on `D3` (max 20,000 kg). The database partial index does not validate weight capacity.
```sql
SELECT a.appointment_id, s.shipment_id, s.load_weight_kg, d.dock_code, d.max_vehicle_weight_kg
FROM appointments a
JOIN shipments s ON s.shipment_id = a.shipment_id
JOIN appointment_slots sl ON sl.slot_id = a.slot_id
JOIN docks d ON d.dock_id = sl.dock_id
WHERE a.is_current = 1 AND s.load_weight_kg > d.max_vehicle_weight_kg;