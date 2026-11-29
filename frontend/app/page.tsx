"use client";

import React, { useEffect, useState } from "react";

const API = "http://127.0.0.1:8000";

type Driver = {
  driver_id: string;
  driver_name: string;
  phone: string;
  shipments: string;
};

type Slot = {
  slot_id: string;
  dock_code: string;
  slot_start_ts: string;
  slot_end_ts: string;
  slot_status: string;
  block_reason: string | null;
  appointment_id: string | null;
  shipment_id: string | null;
  appointment_status: string | null;
  hold_id: string | null;
  held_shipment_id: string | null;
};

type Dock = {
  dock_id: string;
  dock_code: string;
  dock_type: string;
  max_vehicle_weight_kg: number;
};

type OfferedSlot = {
  slot_id: string;
  dock_code: string;
  dock_type: string;
  slot_start_ts: string;
  slot_end_ts: string;
  requires_manual_approval: boolean;
};

type ToolTrace = {
  tool: string;
  args: Record<string, unknown>;
  result: unknown;
};

type Message = {
  role: "driver" | "agent";
  text: string;
  offered_slots?: OfferedSlot[];
};

type Escalation = {
  escalation_id: string;
  shipment_id: string | null;
  driver_id: string;
  reason_code: string;
  summary: string;
  recommended_action: string;
  created_at: string;
};

type RaceResult = {
  target_slot: string;
  dock_code: string;
  slot_start_ts: string;
  total_requests: number;
  winners_count: number;
  blocked_count: number;
  integrity_passed: boolean;
  details: { shipment_id: string; driver_id: string; ok: boolean; reason?: string; appointment_id?: string }[];
};

const QUICK_PROMPTS = [
  { label: "Delay (SHP1006)", driver: "DRV006", text: "Traffic after Shahpura on SHP1006. Reaching around 11:20. Any slot after 12?" },
  { label: "Reefer No-Slot (SHP1015)", driver: "DRV015", text: "Evening traffic. ETA 6:30 PM. Can the reefer unload tonight?" },
  { label: "Vague Delay (SHP1013)", driver: "DRV013", text: "I am late by one hour." },
  { label: "Ambiguous Driver (DRV004)", driver: "DRV004", text: "I will be late by 45 minutes." },
];

export default function DispatchOS() {
  const [drivers, setDrivers] = useState<Driver[]>([]);
  const [selectedDriver, setSelectedDriver] = useState("DRV006");
  const [sessionId, setSessionId] = useState("sess-DRV006-1");
  const [messages, setMessages] = useState<Message[]>([
    { role: "agent", text: "SetuHaul Dispatch ready. Select a driver or tap a quick scenario below to begin." },
  ]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);

  const [docks, setDocks] = useState<Dock[]>([]);
  const [slots, setSlots] = useState<Slot[]>([]);
  const [traces, setTraces] = useState<ToolTrace[]>([]);
  const [escalations, setEscalations] = useState<Escalation[]>([]);
  const [raceResult, setRaceResult] = useState<RaceResult | null>(null);
  const [raceLoading, setRaceLoading] = useState(false);

  const refreshBoard = async () => {
    try {
      const [ganttRes, escRes] = await Promise.all([
        fetch(`${API}/api/gantt/FAC-JAI-01`),
        fetch(`${API}/api/escalations`),
      ]);
      const gantt = await ganttRes.json();
      const esc = await escRes.json();
      setDocks(gantt.docks || []);
      setSlots(gantt.slots || []);
      setEscalations(Array.isArray(esc) ? esc : []);
    } catch (e) {
      console.error("Failed to refresh board:", e);
    }
  };

  useEffect(() => {
    fetch(`${API}/api/drivers`)
      .then((r) => r.json())
      .then((data) => setDrivers(Array.isArray(data) ? data : []))
      .catch(() => {});
    refreshBoard();
  }, []);

  const switchDriver = (drvId: string) => {
    setSelectedDriver(drvId);
    setSessionId(`sess-${drvId}-${Date.now()}`);
    setMessages([
      { role: "agent", text: `Switched to ${drvId}. Send a delay update or ask for slot options.` },
    ]);
  };

  const sendMessage = async (textOverride?: string, driverOverride?: string) => {
    const msgText = (textOverride ?? input).trim();
    const drvId = driverOverride ?? selectedDriver;
    if (!msgText || loading) return;

    const activeSession = driverOverride ? `sess-${driverOverride}-${Date.now()}` : sessionId;
    if (driverOverride) {
      setSelectedDriver(driverOverride);
      setSessionId(activeSession);
      setMessages([{ role: "driver", text: msgText }]);
    } else {
      setMessages((prev) => [...prev, { role: "driver", text: msgText }]);
    }

    setInput("");
    setLoading(true);
    try {
      const res = await fetch(`${API}/api/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: activeSession, driver_id: drvId, message: msgText }),
      });
      const data = await res.json();
      setMessages((prev) => [
        ...prev,
        { role: "agent", text: data.reply || "No reply.", offered_slots: data.offered_slots || [] },
      ]);
      if (data.tool_trace?.length) {
        setTraces((prev) => [...data.tool_trace, ...prev].slice(0, 20));
      }
      await refreshBoard();
    } catch {
      setMessages((prev) => [
        ...prev,
        { role: "agent", text: "Error reaching backend. Make sure uvicorn is running on port 8000." },
      ]);
    } finally {
      setLoading(false);
    }
  };

  const runRaceCondition = async () => {
    setRaceLoading(true);
    try {
      const res = await fetch(`${API}/api/simulate-race`, { method: "POST" });
      const data = await res.json();
      setRaceResult(data);
      await refreshBoard();
    } finally {
      setRaceLoading(false);
    }
  };

  const formatTime = (iso: string) => iso?.slice(11, 16) || "";

  const getCellStyle = (slot: Slot) => {
    if (slot.slot_status !== "OPEN") {
      return "bg-red-950/70 border-red-500/50 text-red-300";
    }
    if (slot.held_shipment_id) {
      return "bg-amber-500/20 border-amber-400 text-amber-200 animate-pulse";
    }
    if (slot.appointment_status === "CONFIRMED") {
      return "bg-emerald-500/20 border-emerald-500/60 text-emerald-200";
    }
    if (slot.appointment_status === "PENDING_CONFIRMATION") {
      return "bg-amber-500/20 border-amber-500/60 text-amber-200";
    }
    if (slot.appointment_status === "IN_PROGRESS" || slot.appointment_status === "COMPLETED") {
      return "bg-slate-700/80 border-slate-500 text-slate-200";
    }
    return "bg-[#161B22] border-[#262C36] text-slate-500 hover:border-slate-600";
  };

  return (
    <div className="min-h-screen bg-[#0E1116] text-slate-100 flex flex-col font-sans">
      {/* TOP BAR */}
      <header className="h-14 border-b border-[#262C36] bg-[#161B22] px-5 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="w-2.5 h-2.5 rounded-full bg-emerald-400 animate-pulse" />
          <h1 className="font-bold tracking-tight text-base">
            SETUHAUL <span className="text-cyan-400 font-mono text-xs ml-1">DISPATCH OS</span>
          </h1>
          <span className="text-xs px-2 py-0.5 rounded bg-[#0E1116] border border-[#262C36] text-slate-400">
            FAC-JAI-01 • Jaipur DC • 04 Aug 2026 (IST)
          </span>
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={refreshBoard}
            className="text-xs px-3 py-1.5 rounded bg-[#0E1116] border border-[#262C36] hover:border-slate-500 text-slate-300 cursor-pointer"
          >
            ↻ Refresh Board
          </button>
          <button
            onClick={runRaceCondition}
            disabled={raceLoading}
            className="text-xs font-semibold px-3.5 py-1.5 rounded bg-red-600 hover:bg-red-500 text-white shadow cursor-pointer disabled:opacity-50"
          >
            {raceLoading ? "Firing 5 Requests..." : "⚡ Simulate Race Condition (5 Trucks → 1 Slot)"}
          </button>
        </div>
      </header>

      {/* 3-PANE WORKSPACE */}
      <main className="flex-1 grid grid-cols-12 gap-4 p-4 overflow-hidden">
        {/* LEFT PANE: DRIVER FIELD CHAT (DAYLIGHT MOBILE FRAME) */}
        <section className="col-span-12 lg:col-span-3 flex flex-col bg-[#F8FAFC] text-[#0F172A] rounded-2xl border-4 border-[#262C36] shadow-2xl overflow-hidden h-[calc(100vh-5.5rem)]">
          <div className="bg-[#0F172A] text-white p-3">
            <div className="flex items-center justify-between mb-2">
              <span className="text-xs font-mono uppercase tracking-wider text-cyan-400">Driver Cab Simulator</span>
              <span className="text-[10px] bg-emerald-500/20 text-emerald-300 px-2 py-0.5 rounded-full">Daylight Mode</span>
            </div>
            <select
              value={selectedDriver}
              onChange={(e) => switchDriver(e.target.value)}
              className="w-full text-xs bg-slate-800 text-white border border-slate-700 rounded-lg px-2.5 py-1.5"
            >
              {drivers.map((d) => (
                <option key={d.driver_id} value={d.driver_id}>
                  {d.driver_id} — {d.driver_name} ({d.shipments})
                </option>
              ))}
            </select>
          </div>

          {/* Quick Scenario Chips */}
          <div className="p-2 bg-slate-100 border-b border-slate-200 flex flex-wrap gap-1.5">
            {QUICK_PROMPTS.map((q) => (
              <button
                key={q.label}
                onClick={() => sendMessage(q.text, q.driver)}
                className="text-[11px] font-medium px-2 py-1 rounded-md bg-white border border-slate-300 hover:border-slate-500 text-slate-700 cursor-pointer"
              >
                {q.label}
              </button>
            ))}
          </div>

          {/* Chat Messages */}
          <div className="flex-1 overflow-y-auto p-3 space-y-3">
            {messages.map((m, i) => (
              <div key={i} className={`flex flex-col ${m.role === "driver" ? "items-end" : "items-start"}`}>
                <div
                  className={`max-w-[90%] rounded-xl px-3 py-2 text-xs whitespace-pre-wrap leading-relaxed shadow-sm ${
                    m.role === "driver"
                      ? "bg-[#0F172A] text-white"
                      : "bg-white border border-slate-200 text-slate-800"
                  }`}
                >
                  {m.text}
                </div>
                {m.offered_slots && m.offered_slots.length > 0 && (
                  <div className="mt-2 w-full space-y-1.5">
                    <div className="text-[10px] font-semibold uppercase text-slate-500">Tap a slot to book:</div>
                    {m.offered_slots.slice(0, 3).map((s) => (
                      <button
                        key={s.slot_id}
                        onClick={() =>
                          sendMessage(`Yes, please confirm slot ${s.slot_id} on Dock ${s.dock_code} (${formatTime(s.slot_start_ts)}–${formatTime(s.slot_end_ts)}).`)
                        }
                        className="w-full text-left p-2 rounded-lg bg-emerald-50 border border-emerald-300 hover:bg-emerald-100 flex items-center justify-between cursor-pointer"
                      >
                        <div>
                          <div className="text-xs font-bold text-emerald-900">
                            Dock {s.dock_code} • {formatTime(s.slot_start_ts)}–{formatTime(s.slot_end_ts)}
                          </div>
                          <div className="text-[10px] text-emerald-700">
                            {s.slot_id} • {s.dock_type}
                            {s.requires_manual_approval ? " • ⚠️ Manual Approval" : ""}
                          </div>
                        </div>
                        <span className="text-[11px] font-bold bg-emerald-600 text-white px-2 py-1 rounded">
                          Book →
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))}
            {loading && <div className="text-xs text-slate-400 italic">Checking deterministic schedule...</div>}
          </div>

          {/* Input Box */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              sendMessage();
            }}
            className="p-2.5 bg-white border-t border-slate-200 flex gap-2"
          >
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Type as driver..."
              className="flex-1 text-xs px-3 py-2 rounded-lg border border-slate-300 focus:outline-none focus:border-slate-600"
            />
            <button
              type="submit"
              disabled={loading}
              className="px-3.5 py-2 rounded-lg bg-[#0F172A] text-white text-xs font-semibold hover:bg-slate-800 cursor-pointer disabled:opacity-50"
            >
              Send
            </button>
          </form>
        </section>

        {/* CENTER PANE: LIVE FACILITY DOCK GANTT */}
        <section className="col-span-12 lg:col-span-6 bg-[#161B22] border border-[#262C36] rounded-xl p-4 flex flex-col h-[calc(100vh-5.5rem)] overflow-hidden">
          <div className="flex items-center justify-between mb-3">
            <div>
              <h2 className="text-sm font-bold text-white">Live Dock Schedule — Jaipur DC</h2>
              <p className="text-xs text-slate-400">Real-time capacity view across D1–D6 (08:00 – 22:00 IST)</p>
            </div>
            <div className="flex items-center gap-3 text-[11px]">
              <span className="flex items-center gap-1"><i className="w-2.5 h-2.5 rounded bg-emerald-500/60 inline-block" /> Confirmed</span>
              <span className="flex items-center gap-1"><i className="w-2.5 h-2.5 rounded bg-amber-500/60 inline-block" /> Pending/Hold</span>
              <span className="flex items-center gap-1"><i className="w-2.5 h-2.5 rounded bg-red-500/60 inline-block" /> Blocked</span>
            </div>
          </div>

          <div className="flex-1 overflow-auto space-y-3 pr-1">
            {docks.map((dock) => {
              const dockSlots = slots.filter((s) => s.dock_code === dock.dock_code);
              return (
                <div key={dock.dock_id} className="bg-[#0E1116] border border-[#262C36] rounded-lg p-2.5">
                  <div className="flex items-center justify-between mb-2">
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-bold text-xs text-white px-2 py-0.5 rounded bg-[#161B22] border border-[#262C36]">
                        {dock.dock_code}
                      </span>
                      <span className="text-[11px] font-semibold text-cyan-400">{dock.dock_type}</span>
                    </div>
                    <span className="text-[11px] text-slate-400">Max {(dock.max_vehicle_weight_kg / 1000).toFixed(0)}t</span>
                  </div>
                  <div className="grid grid-cols-7 gap-1.5">
                    {dockSlots.map((s) => (
                      <div
                        key={s.slot_id}
                        title={`${s.slot_id} | ${s.block_reason || s.appointment_status || "OPEN"}`}
                        className={`p-1.5 rounded border text-[10px] leading-tight transition-all ${getCellStyle(s)}`}
                      >
                        <div className="font-mono opacity-80">{formatTime(s.slot_start_ts)}</div>
                        <div className="font-bold truncate mt-0.5">
                          {s.slot_status !== "OPEN"
                            ? "BLOCKED"
                            : s.held_shipment_id
                            ? `HOLD ${s.held_shipment_id.replace("SHP", "")}`
                            : s.shipment_id
                            ? s.shipment_id.replace("SHP", "#")
                            : "Open"}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        {/* RIGHT PANE: FDE X-RAY & ESCALATION QUEUE */}
        <section className="col-span-12 lg:col-span-3 flex flex-col gap-4 h-[calc(100vh-5.5rem)] overflow-y-auto">
          {/* Race Condition Proof Card */}
          {raceResult && (
            <div className="bg-[#161B22] border border-emerald-500/60 rounded-xl p-3">
              <div className="flex items-center justify-between mb-1">
                <span className="text-xs font-bold text-emerald-400">
                  {raceResult.integrity_passed ? "✅ INTEGRITY PROOF PASSED" : "❌ DOUBLE BOOKING DETECTED"}
                </span>
                <span className="text-[10px] font-mono text-slate-400">{raceResult.target_slot}</span>
              </div>
              <p className="text-[11px] text-slate-300 mb-2">
                {raceResult.total_requests} simultaneous requests hit Dock {raceResult.dock_code} ({formatTime(raceResult.slot_start_ts)}):{" "}
                <strong className="text-emerald-300">{raceResult.winners_count} Winner</strong>,{" "}
                <strong className="text-red-300">{raceResult.blocked_count} Blocked</strong>.
              </p>
              <div className="space-y-1">
                {raceResult.details.map((d) => (
                  <div key={d.shipment_id} className="text-[10px] font-mono flex justify-between px-2 py-1 rounded bg-[#0E1116]">
                    <span>{d.shipment_id}</span>
                    <span className={d.ok ? "text-emerald-400 font-bold" : "text-red-400"}>
                      {d.ok ? `BOOKED (${d.appointment_id})` : d.reason}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Human Escalation Queue */}
          <div className="bg-[#161B22] border border-[#262C36] rounded-xl p-3">
            <div className="flex items-center justify-between mb-2">
              <h3 className="text-xs font-bold text-red-400 uppercase tracking-wider">Human Escalation Queue</h3>
              <span className="text-[10px] px-2 py-0.5 rounded-full bg-red-500/20 text-red-300 font-mono">
                {escalations.length} Open
              </span>
            </div>
            {escalations.length === 0 ? (
              <p className="text-xs text-slate-500">No escalations yet. Try the "Reefer No-Slot" scenario!</p>
            ) : (
              <div className="space-y-2">
                {escalations.map((e) => (
                  <div key={e.escalation_id} className="p-2.5 rounded-lg bg-red-950/30 border border-red-500/40 text-xs">
                    <div className="flex justify-between font-mono text-[10px] text-red-300 mb-1">
                      <span>{e.escalation_id} • {e.shipment_id || "UNKNOWN"}</span>
                      <span>{e.reason_code}</span>
                    </div>
                    <p className="text-slate-200 text-[11px]">{e.summary}</p>
                    <p className="text-amber-300 text-[10px] mt-1">Action: {e.recommended_action}</p>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* FDE X-Ray Tool Trace */}
          <div className="bg-[#161B22] border border-[#262C36] rounded-xl p-3 flex-1">
            <h3 className="text-xs font-bold text-cyan-400 uppercase tracking-wider mb-2">
              FDE X-Ray (Deterministic Tool Calls)
            </h3>
            {traces.length === 0 ? (
              <p className="text-xs text-slate-500">Send a driver message to inspect live tool calls and DB checks.</p>
            ) : (
              <div className="space-y-2">
                {traces.map((t, idx) => (
                  <div key={idx} className="p-2 rounded-lg bg-[#0E1116] border border-[#262C36] font-mono text-[10px]">
                    <div className="text-cyan-400 font-bold">🔧 {t.tool}</div>
                    <div className="text-slate-400 truncate mt-0.5">args: {JSON.stringify(t.args)}</div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}