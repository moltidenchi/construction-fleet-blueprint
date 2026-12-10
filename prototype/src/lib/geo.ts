import type { LngLat } from "../data/fleet";

const M_PER_DEG = 111_320;

export function circlePolygon(center: LngLat, radiusM: number, steps = 48): LngLat[] {
  const [lon, lat] = center;
  const ring: LngLat[] = [];
  for (let i = 0; i <= steps; i++) {
    const t = (i / steps) * Math.PI * 2;
    ring.push([
      lon + (radiusM * Math.cos(t)) / (M_PER_DEG * Math.cos((lat * Math.PI) / 180)),
      lat + (radiusM * Math.sin(t)) / M_PER_DEG,
    ]);
  }
  return ring;
}

export function distanceM(a: LngLat, b: LngLat): number {
  const dx = (b[0] - a[0]) * M_PER_DEG * Math.cos((a[1] * Math.PI) / 180);
  const dy = (b[1] - a[1]) * M_PER_DEG;
  return Math.hypot(dx, dy);
}
