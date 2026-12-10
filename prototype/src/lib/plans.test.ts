import { describe, expect, it } from "vitest";
import core from "../data/core-results.json";
import { type Incident, type Option, rankOptions } from "./plans";

const incident = core.incident as unknown as Incident;
const options = core.options as unknown as Option[];

describe("TS ranker parity with fleetcore.plans", () => {
  it("reproduces the exported ranking with default weights", () => {
    const ts = rankOptions(incident, options, { cost: 0.45, delay: 0.35, risk: 0.2 });
    expect(ts.map((r) => [r.option.option_id, r.rank, r.score])).toEqual(
      core.ranking.map((r) => [r.option_id, r.rank, r.score]),
    );
    ts.forEach((r, i) => {
      const py = core.ranking[i]!;
      expect(r.delay_h).toBeCloseTo(py.delay_h, 2);
      expect(r.total_cost).toBeCloseTo(py.total_cost, 1);
      expect(r.reasons).toEqual(py.reasons);
    });
  });

  it("re-ranks when time matters more than money", () => {
    const fast = rankOptions(incident, options, { cost: 0, delay: 1, risk: 0 });
    expect(fast[0]!.delay_h).toBeLessThanOrEqual(fast[1]!.delay_h);
  });

  it("rejects all-zero weights", () => {
    expect(() => rankOptions(incident, options, { cost: 0, delay: 0, risk: 0 })).toThrow();
  });
});
