import { describe, expect, it } from "vitest";
import { ALERT_STATUS, SEVERITY, alertActions, eventKey, typeLabel } from "./alerts";

describe("alert helpers", () => {
  it("builds the same event keys as the backend (see backend alert_rules.event_key)", () => {
    expect(eventKey(1, "zone_enter", 3, 7, 12)).toBe("1:z:3:7:enter:12");
    expect(eventKey(1, "zone_exit", 3, 7, 12)).toBe("1:z:3:7:exit:12");
    expect(eventKey(2, "line_cross", 5, 7, 12, "b_to_a")).toBe("2:l:5:7:b_to_a:12");
  });
  it("allows only the lifecycle transitions the backend allows", () => {
    expect(alertActions("new")).toEqual({ acknowledge: true, resolve: true, reopen: false });
    expect(alertActions("acknowledged")).toEqual({ acknowledge: false, resolve: true, reopen: false });
    expect(alertActions("resolved")).toEqual({ acknowledge: false, resolve: false, reopen: true });
  });
  it("every severity has an icon and a text label (never colour alone) and ranks are ordered", () => {
    for (const m of Object.values(SEVERITY)) { expect(m.icon).toBeTruthy(); expect(m.label.length).toBeGreaterThan(2); }
    expect(SEVERITY.normal.rank < SEVERITY.warning.rank && SEVERITY.warning.rank < SEVERITY.critical.rank).toBe(true);
    expect(SEVERITY.warning.tone).not.toBe(SEVERITY.critical.tone);
    expect(Object.keys(ALERT_STATUS)).toEqual(["new", "acknowledged", "resolved"]);
  });
  it("labels alert types", () => {
    expect(typeLabel("restricted_zone_entry")).toBe("Restricted zone entry");
    expect(typeLabel("some_new_type")).toBe("some new type");
  });
});
