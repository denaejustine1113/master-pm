import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import brainFx from "@fixtures/brain_status.json";
import { BrainPanel } from "./Brain";

const newer = { id: "claude-opus-5-7", input_per_mtok: 6, output_per_mtok: 30, default: true, long_prompt: null };
let sent: any[] = [];

function show(over: Record<string, unknown>) {
  const status = { ...(brainFx as any), enabled: false, model: "claude-opus-5-5", ...over };
  status.models = [newer, ...status.models];
  sent = [];
  vi.stubGlobal("fetch", vi.fn(async (_url: unknown, init?: RequestInit) => {
    if (init?.method === "PUT") sent.push(JSON.parse(String(init.body)));
    return new Response(JSON.stringify(status), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
  render(<QueryClientProvider client={new QueryClient()}><BrainPanel projectId="p" /></QueryClientProvider>);
}
afterEach(() => vi.unstubAllGlobals());

describe("newer Claude versions on the Brain page", () => {
  it("offers a newer version with its price and selects it only on click", async () => {
    show({ upgrade: newer });
    expect(await screen.findByLabelText("Newer model available")).toHaveTextContent("costs $6 / 30 per million tokens");
    expect(screen.getByRole("radio", { name: /claude-opus-5-5/ })).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Select claude-opus-5-7" }));
    expect(screen.getByRole("radio", { name: /claude-opus-5-7/ })).toBeChecked();
    expect(screen.queryByLabelText("Newer model available")).toBeNull();
    expect(sent).toEqual([]);                                             // nothing changes until the brain is turned on
  });

  it("needs an exact YES to switch while the brain is on", async () => {
    show({ enabled: true, llm_budget: 5, upgrade: newer });
    await userEvent.type(await screen.findByLabelText("Type YES to switch"), "YES");
    await userEvent.click(screen.getByRole("button", { name: /Switch/ }));
    expect(sent).toEqual([{ enabled: true, confirmation: "YES", model: "claude-opus-5-7" }]);
  });

  it("says when the account can no longer use the saved model, and where the list came from", async () => {
    show({ model_available: false, models_source: { live: true, provider: "openrouter", checked_at: "2026-12-25T12:00:00Z" } });
    expect(await screen.findByText(/is no longer available to your account/)).toBeInTheDocument();
    expect(screen.getByText(/Models your OpenRouter account can use, checked/)).toBeInTheDocument();
  });
});
