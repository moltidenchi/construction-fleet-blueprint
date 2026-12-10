/** Synthetic deliveries for the dispatcher and customer portals. */
export interface Delivery {
  id: string;
  projectId: string;
  customerId: string;
  vehicle: string;
  material: string;
  qty: string;
  status: "Planned" | "Dispatched" | "En route" | "Arrived" | "Accepted" | "Rejected";
  eta: string;
  deadline?: string;
  pod?: string;
}

export const deliveries: Delivery[] = [
  { id: "D-3381", projectId: "P-07", customerId: "C-02", vehicle: "MX-01", material: "C30/37 concrete", qty: "8 m3", status: "En route", eta: "11:16", deadline: "11:28" },
  { id: "D-3380", projectId: "P-21", customerId: "C-01", vehicle: "TR-31", material: "Crushed aggregate 0/32", qty: "24 t", status: "Accepted", eta: "09:05", pod: "Photo + signature, 24.2 t weighbridge" },
  { id: "D-3382", projectId: "P-21", customerId: "C-01", vehicle: "TR-31", material: "Crushed aggregate 0/32", qty: "24 t", status: "Dispatched", eta: "11:40" },
  { id: "D-3377", projectId: "P-21", customerId: "C-01", vehicle: "TR-14", material: "Topsoil", qty: "18 t", status: "Rejected", eta: "08:20", pod: "Rejected: contaminated load (photo attached)" },
  { id: "D-3383", projectId: "P-12", customerId: "C-02", vehicle: "TR-40", material: "Excavator transfer (lowbed)", qty: "1 unit", status: "Planned", eta: "pending plan" },
  { id: "D-3379", projectId: "P-07", customerId: "C-02", vehicle: "TR-21", material: "Rebar bundles", qty: "6 t", status: "Arrived", eta: "10:02" },
];
