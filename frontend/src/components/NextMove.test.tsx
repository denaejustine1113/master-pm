import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import type { NextMove, Overview } from "../api/types";
import { NextMovePanel, notStarted, sameMove } from "./NextMove";

const move = (x: Partial<NextMove> = {}): NextMove => ({ kind: "drift", title: "Fix the drift", why: "It did more.", page: "/assignments/M3.1", step_key: "M3.1", ...x });

describe("next move", () => {
  it("compares what to do, not how the reason is worded", () => {
    expect(sameMove(move(), move({ why: "Reworded" }))).toBe(true);
    expect(sameMove(move(), move({ kind: "late" }))).toBe(false);
    expect(sameMove(undefined, move())).toBe(false);          // a turn saved before moves were recorded is out of date
  });
  it("shows one move, its reason, a way there, and counts what else is waiting", () => {
    render(<MemoryRouter><NextMovePanel projectId="p1" v={{ next_move: move(), also: [move({ page: "/gates#G2", title: "Pass G2", kind: "decision" })], also_more: 3 }} /></MemoryRouter>);
    expect(screen.getByText("It did more.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Go to it/ })).toHaveAttribute("href", "/p/p1/assignments/M3.1");
    expect(screen.getByText("Also waiting (4)")).toBeInTheDocument();
  });
  it("shows the next move once there is a plan, even without a kickoff", () => {
    const o = (exists: boolean) => ({ project: { settings: {} }, findings: { open: {}, total: 0 }, plan: { exists } }) as unknown as Overview;
    expect(notStarted(o(false))).toBe(true);
    expect(notStarted(o(true))).toBe(false);
  });
});
