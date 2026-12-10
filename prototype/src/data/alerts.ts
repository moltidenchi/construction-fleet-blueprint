/**
 * Alert inbox seed. The first entries are produced by fleetcore's AlertEngine
 * (exported to core-results.json); the rest are hand-written synthetic examples
 * that follow the same explanation / estimated cost / recommended action shape.
 */
import core from "./core-results.json";

export type Severity = "critical" | "high" | "info";
export type Category = "Health & safety" | "Security" | "Operations" | "Delivery" | "Commercial" | "Device health";
export type AlertStatus = "open" | "acked" | "snoozed" | "resolved";

export interface HistoryItem { at: string; action: string; actor: string; note?: string }

export interface InboxAlert {
  id: string;
  severity: Severity;
  category: Category;
  title: string;
  assetId: string | null;
  at: string; // HH:MM local, synthetic day
  explanation: string;
  cost: number;
  costBasis: string;
  action: string;
  status: AlertStatus;
  escalationLevel: number;
  assignee: string | null;
  snoozedUntil: string | null;
  source: "fleetcore engine" | "synthetic";
  link?: { view: string; label: string };
  history: HistoryItem[];
}

const fromCore = (ruleId: string) => core.alerts.find((a) => a.rule_id === ruleId)!;
const overheat = fromCore("engine_overheat");
const idle = fromCore("excessive_idle");
const fuel = fromCore("stationary_fuel_loss");

export const ESCALATION_CHAIN = ["Site supervisor", "Fleet manager", "Operations director"];

export const seedAlerts: InboxAlert[] = [
  {
    id: "AL-1042", severity: "critical", category: "Health & safety", title: "Red stop lamp: engine coolant above normal",
    assetId: "EX-07", at: "09:42",
    explanation: "EX-07 22 t excavator reports DM1 red stop lamp, SPN 110 (engine coolant temperature) FMI 0 (above normal, most severe) at Riverside Trench. Engine shut down by operator.",
    cost: 7800, costBasis: "expected downtime 30 h x EUR 260/h (crew + task delay)",
    action: "Keep the machine stopped. Review ranked alternatives for task T-4471 and dispatch the best option.",
    status: "acked", escalationLevel: 1, assignee: "Fleet manager", snoozedUntil: null, source: "synthetic",
    link: { view: "plans", label: "Open Alternative Plans" },
    history: [
      { at: "09:42", action: "Opened", actor: "system" },
      { at: "09:42", action: "Notified site supervisor (push + SMS)", actor: "system" },
      { at: "09:47", action: "Escalated to fleet manager", actor: "system" },
      { at: "09:49", action: "Acknowledged", actor: "Fleet manager", note: "Mechanic requested" },
    ],
  },
  {
    id: "AL-1041", severity: "critical", category: "Health & safety", title: "Engine overheating",
    assetId: "EX-07", at: "09:33", explanation: overheat.explanation,
    cost: Number(overheat.estimated_cost), costBasis: "avoided damage estimate (fixed per rule)",
    action: overheat.recommended_action, status: "resolved", escalationLevel: overheat.escalation_level,
    assignee: null, snoozedUntil: null, source: "fleetcore engine",
    history: [
      { at: "09:33", action: "Opened", actor: "system" },
      { at: "09:33", action: "Notified operator, site supervisor", actor: "system" },
      { at: "09:42", action: "Grouped into AL-1042 (same root cause)", actor: "system" },
      { at: "09:43", action: "Resolved", actor: "Site supervisor", note: "Superseded by stop-lamp alert" },
    ],
  },
  {
    id: "AL-1045", severity: "critical", category: "Operations", title: "Wind above crane lifting limit",
    assetId: "CR-02", at: "10:20",
    explanation: "Forecast gusts of 17 m/s at Ring Road Bridge from 11:00 to 14:00 exceed the 14 m/s limit configured for CR-02 90 t crawler crane. Two lifts are scheduled in that window.",
    cost: 1060, costBasis: "crane idle 3 h x EUR 70/h + lift crew 4 x 3 h x EUR 71/h",
    action: "Move the girder lifts to 15:00 or tomorrow 07:00; reassign the lift crew to formwork in the meantime.",
    status: "open", escalationLevel: 0, assignee: null, snoozedUntil: null, source: "synthetic",
    history: [{ at: "10:20", action: "Opened", actor: "system" }],
  },
  {
    id: "AL-1046", severity: "high", category: "Delivery", title: "Concrete discharge deadline at risk",
    assetId: "MX-01", at: "10:24",
    explanation: "MX-01 concrete mixer batched 8 m3 C30/37 at 09:58; the 90-minute discharge limit ends 11:28. Revised ETA at Ring Road Bridge is 11:16 because of congestion, leaving 12 minutes on site.",
    cost: 960, costBasis: "8 m3 x EUR 120/m3 load at risk",
    action: "Tell the pour crew to be ready at 11:10 and keep the pump primed; reroute via the ring road if delay grows.",
    status: "open", escalationLevel: 0, assignee: "Dispatcher", snoozedUntil: null, source: "synthetic",
    history: [{ at: "10:24", action: "Opened", actor: "system" }, { at: "10:25", action: "Assigned", actor: "system", note: "Dispatcher (rule scope)" }],
  },
  {
    id: "AL-1043", severity: "high", category: "Operations", title: "Excessive idling",
    assetId: "LD-03", at: "07:40", explanation: idle.explanation,
    cost: Number(idle.estimated_cost), costBasis: "52 min x EUR 31/h idle cost",
    action: idle.recommended_action, status: "open", escalationLevel: 0, assignee: null, snoozedUntil: null, source: "fleetcore engine",
    history: [{ at: "07:40", action: "Opened", actor: "system" }, { at: "08:10", action: "Reminder sent", actor: "system" }],
  },
  {
    id: "AL-1044", severity: "high", category: "Security", title: "Fuel loss while stationary",
    assetId: "GN-02", at: "09:55", explanation: fuel.explanation,
    cost: Number(fuel.estimated_cost), costBasis: "61 L x EUR 1.62/L",
    action: fuel.recommended_action, status: "open", escalationLevel: 0, assignee: null, snoozedUntil: null, source: "fleetcore engine",
    history: [{ at: "09:55", action: "Opened", actor: "system" }],
  },
  {
    id: "AL-1039", severity: "high", category: "Operations", title: "Route deviation onto weight-restricted road",
    assetId: "TR-15", at: "08:52",
    explanation: "TR-15 4-axle tipper (32 t loaded) left the planned haul route towards a road signed 12 t. Deviation 1.4 km from plan.",
    cost: 400, costBasis: "typical fine + extra 9 km detour",
    action: "Call the driver and return to the planned route; check that the navigation app uses the truck profile.",
    status: "resolved", escalationLevel: 0, assignee: "Dispatcher", snoozedUntil: null, source: "synthetic",
    history: [{ at: "08:52", action: "Opened", actor: "system" }, { at: "08:55", action: "Acknowledged", actor: "Dispatcher" }, { at: "09:03", action: "Resolved", actor: "system", note: "Back on route" }],
  },
  {
    id: "AL-1038", severity: "high", category: "Commercial", title: "Rented-in excavator idle",
    assetId: "EX-12", at: "07:00",
    explanation: "EX-12 22 t excavator (rented in) averaged 1.3 engine hours per day over the last 3 working days at Logistics Park.",
    cost: 1920, costBasis: "3 days x EUR 640/day rental",
    action: "Off-hire EX-12 or move it to Riverside Trench to cover the EX-07 breakdown.",
    status: "open", escalationLevel: 0, assignee: null, snoozedUntil: null, source: "synthetic",
    history: [{ at: "07:00", action: "Opened (daily summary rule)", actor: "system" }],
  },
  {
    id: "AL-1037", severity: "high", category: "Commercial", title: "Supplier invoice discrepancy",
    assetId: "EX-12", at: "07:05",
    explanation: "Supplier invoice for EX-12 exceeds the contract rating of recorded usage by EUR 2,230.62 (7 line findings + weekly cap not applied).",
    cost: 2230.62, costBasis: "supplier total minus contract rating of ledger hours",
    action: "Open the reconciliation, review the evidence and send the dispute to the supplier.",
    status: "open", escalationLevel: 0, assignee: "Finance", snoozedUntil: null, source: "fleetcore engine",
    link: { view: "billing", label: "Open Reconciliation" },
    history: [{ at: "07:05", action: "Opened", actor: "system" }],
  },
  {
    id: "AL-1036", severity: "high", category: "Device health", title: "Tracker offline",
    assetId: "LT-02", at: "04:10",
    explanation: "No data from LT-02 light tower for 6 h 20 min; last position Riverside Trench, backup battery 18% at last report.",
    cost: 0, costBasis: "no direct cost; asset visibility lost",
    action: "Check the tracker power lead at the next site walk; book the installer if still offline tomorrow.",
    status: "snoozed", escalationLevel: 0, assignee: "Site supervisor", snoozedUntil: "12:00", source: "synthetic",
    history: [{ at: "04:10", action: "Opened", actor: "system" }, { at: "07:15", action: "Snoozed until 12:00", actor: "Site supervisor" }],
  },
  {
    id: "AL-1035", severity: "critical", category: "Security", title: "Movement outside approved hours",
    assetId: "PK-02", at: "02:14",
    explanation: "PK-02 pickup moved 1.2 km at 38 km/h from Depot North at 02:14, outside approved hours 06:00-20:00.",
    cost: 34000, costBasis: "replacement value exposure",
    action: "Call the depot contact; if unauthorised, enable the immobiliser and report to police.",
    status: "resolved", escalationLevel: 2, assignee: "Security", snoozedUntil: null, source: "synthetic",
    history: [
      { at: "02:14", action: "Opened", actor: "system" },
      { at: "02:14", action: "Notified security on-call (voice call)", actor: "system" },
      { at: "02:19", action: "Escalated to fleet manager", actor: "system" },
      { at: "02:22", action: "Acknowledged", actor: "Security" },
      { at: "02:40", action: "Resolved", actor: "Security", note: "Authorised emergency call-out" },
    ],
  },
  {
    id: "AL-1034", severity: "info", category: "Commercial", title: "Rental hour limit approaching",
    assetId: "CR-02", at: "07:00",
    explanation: "Contract RC-2207 for CR-02 has used 86% of its 400-hour limit; at the current rate it is reached in 6 working days.",
    cost: 0, costBasis: "information",
    action: "Extend the contract or plan the return before the limit.",
    status: "open", escalationLevel: 0, assignee: null, snoozedUntil: null, source: "synthetic",
    history: [{ at: "07:00", action: "Added to daily summary", actor: "system" }],
  },
  {
    id: "AL-1033", severity: "info", category: "Health & safety", title: "Service due soon",
    assetId: "GN-01", at: "07:00",
    explanation: "GN-01 60 kVA generator reaches its 500-hour service in 40 engine hours (about 4 working days).",
    cost: 0, costBasis: "information",
    action: "Book the service for next week; GN-03 at Depot North can cover.",
    status: "open", escalationLevel: 0, assignee: null, snoozedUntil: null, source: "synthetic",
    history: [{ at: "07:00", action: "Added to daily summary", actor: "system" }],
  },
  {
    id: "AL-1032", severity: "info", category: "Health & safety", title: "Operator certification expiring",
    assetId: "CR-01", at: "07:00",
    explanation: "Operator badge OP-118 (assigned to CR-01) has a crane operator certificate that expires in 21 days.",
    cost: 0, costBasis: "information",
    action: "Schedule the renewal; the dispatcher will block assignment after expiry.",
    status: "open", escalationLevel: 0, assignee: null, snoozedUntil: null, source: "synthetic",
    history: [{ at: "07:00", action: "Added to daily summary", actor: "system" }],
  },
];
