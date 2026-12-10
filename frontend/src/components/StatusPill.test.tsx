import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PILL_LABELS, StatusCell, StatusPill, pillState, type PillState } from "./StatusPill";

describe("StatusPill", () => {
  it("labels", () => {
    const estados = Object.keys(PILL_LABELS) as PillState[];
    expect(estados).toHaveLength(6);
    for (const estado of estados) {
      const { unmount } = render(<StatusPill state={estado} />);
      expect(screen.getByText(PILL_LABELS[estado])).toBeInTheDocument();
      unmount();
    }
    expect(Object.values(PILL_LABELS)).toEqual(["Running", "Waiting for answer", "Stopped", "Failed", "Merged", "Queued"]);
  });

  it("running shows attempt and live dot", () => {
    const { unmount } = render(<StatusPill state="running" attempt={{ n: 3, limit: 5 }} />);
    expect(screen.getByText("Running · attempt 3/5")).toBeInTheDocument();
    expect(screen.getByTestId("live-dot")).toBeInTheDocument();
    unmount();
    for (const estado of ["waiting", "stopped", "failed", "merged", "queued"] as const) {
      const r = render(<StatusPill state={estado} />);
      expect(screen.queryByTestId("live-dot")).toBeNull();
      r.unmount();
    }
  });

  it("only six states", () => {
    for (const estado of Object.keys(PILL_LABELS)) expect(pillState(estado)).toBe(estado);
    for (const outro of ["idle", "legacy", null, undefined, "bogus"]) expect(pillState(outro)).toBeNull();
    // @ts-expect-error "idle" não é um estado do pill
    render(<StatusPill state="idle" />);
  });

  it("cell dash", () => {
    const { container } = render(<StatusCell state="idle" />);
    expect(container).toHaveTextContent("—");
    expect(screen.queryByTestId("status-pill")).toBeNull();
  });
});
