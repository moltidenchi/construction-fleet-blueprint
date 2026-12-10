import { seedAlerts, type InboxAlert, ESCALATION_CHAIN } from "./data/alerts";
import { NOW } from "./data/fleet";
import { clock } from "./lib/format";

export type Role = "fleet_manager" | "dispatcher" | "finance" | "customer";
export const ROLE_LABEL: Record<Role, string> = {
  fleet_manager: "Fleet manager",
  dispatcher: "Dispatcher",
  finance: "Finance",
  customer: "Customer (Northgate)",
};
export const CUSTOMER_ID = "C-01";

type Listener = () => void;

class Store {
  role: Role = "fleet_manager";
  minute = NOW;
  alerts: InboxAlert[] = structuredClone(seedAlerts);
  decision: { optionId: string; at: string } | null = null;
  private listeners = new Set<Listener>();

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }
  emit(): void {
    this.listeners.forEach((fn) => fn());
  }
  setRole(r: Role): void {
    this.role = r;
    this.emit();
  }

  private log(a: InboxAlert, action: string, note?: string): void {
    a.history.push({ at: clock(this.minute), action, actor: ROLE_LABEL[this.role], note });
  }

  find(id: string): InboxAlert {
    const a = this.alerts.find((x) => x.id === id);
    if (!a) throw new Error(`unknown alert ${id}`);
    return a;
  }

  acknowledge(id: string): void {
    const a = this.find(id);
    if (a.status === "resolved") return;
    a.status = "acked";
    this.log(a, "Acknowledged");
    this.emit();
  }

  /** Mirrors fleetcore: critical alerts must be acknowledged before snoozing. */
  snooze(id: string, minutes: number): string | null {
    const a = this.find(id);
    if (a.severity === "critical" && a.status !== "acked") return "Acknowledge this critical alert before snoozing it.";
    a.status = "snoozed";
    a.snoozedUntil = clock(this.minute + minutes);
    this.log(a, `Snoozed until ${a.snoozedUntil}`);
    this.emit();
    return null;
  }

  escalate(id: string): void {
    const a = this.find(id);
    const next = Math.min(a.escalationLevel, ESCALATION_CHAIN.length - 1);
    this.log(a, `Escalated to ${ESCALATION_CHAIN[next]!.toLowerCase()}`, "manual escalation");
    a.escalationLevel = Math.min(a.escalationLevel + 1, ESCALATION_CHAIN.length);
    this.emit();
  }

  assign(id: string, who: string): void {
    const a = this.find(id);
    a.assignee = who;
    this.log(a, "Assigned", who);
    this.emit();
  }

  comment(id: string, text: string): void {
    const a = this.find(id);
    this.log(a, "Comment", text);
    this.emit();
  }

  resolve(id: string): void {
    const a = this.find(id);
    a.status = "resolved";
    this.log(a, "Resolved");
    this.emit();
  }

  decide(optionId: string): void {
    this.decision = { optionId, at: clock(this.minute) };
    const a = this.alerts.find((x) => x.id === "AL-1042");
    if (a) this.log(a, "Plan selected", optionId);
    this.emit();
  }
}

export const store = new Store();
