import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { getResponse } from "msw";
import { db, handlers, resetMockDb } from "../mocks/handlers";
import { Running } from "./Running";

vi.mock("../components/Shell", () => ({ AppShell: ({ children }: any) => <main>{children}</main> }));

const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><MemoryRouter initialEntries={["/p/x/running"]}>
  <Routes><Route path="/p/:id/running" element={<Running />} /></Routes></MemoryRouter></QueryClientProvider>);

describe("Keep it running", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", (url: string, init?: RequestInit) => getResponse(handlers, new Request(new URL(url, location.href), init)));
    resetMockDb(); for (const x of db.plan.steps) x.status = "done"; db.gates.forEach((g: any) => { g.status = "PASSED"; }); db.brain.enabled = true;
  });
  afterEach(() => vi.unstubAllGlobals());

  it("starts from four answers, holds a piece that breaks a rule, and records what's done", async () => {
    const u = userEvent.setup(); show();
    await u.click(await screen.findByRole("button", { name: "Start this routine" }));
    await u.click(await screen.findByRole("button", { name: /Look at how the week went/ }));
    await u.click(screen.getByText("Check it against your rules first"));
    await u.type(screen.getByLabelText(/Paste what was made/), "Grandma Rose's secret recipes");
    await u.click(screen.getByRole("button", { name: "Check it" }));
    expect(await screen.findByText("It breaks one of your rules")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "It’s done" })).toBeNull();
    await u.click(screen.getByRole("button", { name: "It’s fine, keep it" }));
    await u.click(await screen.findByRole("button", { name: "It’s done" }));
    expect(await screen.findByText("What’s been done (1)")).toBeTruthy();
  });

  it("adds money by month, takes an idea, then closes and opens again", async () => {
    const u = userEvent.setup(); show();
    await u.click(await screen.findByRole("button", { name: "Start this routine" }));
    await u.click(await screen.findByRole("button", { name: "Add income or a cost" }));
    await u.type(screen.getByLabelText("How much (USD)"), "95");
    await u.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(within(screen.getByRole("table")).getAllByText("$95.00")).toHaveLength(2));
    await u.click(screen.getByRole("button", { name: "Ask for one idea" }));
    await u.click(await screen.findByRole("button", { name: "Add it" }));
    expect(await screen.findByRole("button", { name: /One more members-only post/ })).toBeTruthy();
    await u.click(screen.getByRole("button", { name: /Close this project/ }));
    await u.click(screen.getByRole("button", { name: "Yes, close it" }));
    await u.click(await screen.findByRole("button", { name: "Open it again" }));
    expect(await screen.findByRole("heading", { name: "What’s due" })).toBeTruthy();
  });
});
