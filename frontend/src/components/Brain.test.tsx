import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import turn03 from "@fixtures/turn_03_brain_reply.json";
import { TurnCard } from "./TurnCard";
import { YesField } from "./YesField";
import { parseEnvLines } from "../screens/Connectors";

const wrap = (ui: React.ReactNode) => render(
  <QueryClientProvider client={new QueryClient()}><MemoryRouter>{ui}</MemoryRouter></QueryClientProvider>);

describe("BrainReply in the turn card (spec §4)", () => {
  it("shows the advisory reply above the card and a closed Why", async () => {
    wrap(<TurnCard projectId="p" turn={turn03 as any} />);
    expect(screen.getByLabelText("Claude reply (advisory)")).toHaveTextContent((turn03 as any).reply);
    const why = screen.getByRole("button", { name: /^Why/ });
    expect(why).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(why);
    expect(screen.getByText((turn03 as any).action.reasoning)).toBeInTheDocument();
    const seen = screen.getByLabelText("What Claude saw");                // exactly what was sent, by name
    for (const e of (turn03 as any).brain_context.excerpts) expect(seen).toHaveTextContent(e.filename);
  });

  it("shows brain_error as an amber notice and keeps the 4-part card complete", () => {
    wrap(<TurnCard projectId="p" turn={{ ...(turn03 as any), reply: null, brain_error: "LLM budget exhausted" }} />);
    expect(screen.getByText("The brain couldn’t answer this turn")).toBeInTheDocument();
    expect(screen.getByText("LLM budget exhausted")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "The one decision" })).toBeInTheDocument();
  });

  it("preview mode renders no decision controls", () => {
    wrap(<TurnCard projectId="p" turn={turn03 as any} preview />);
    expect(screen.queryByRole("group", { name: "The one decision" })).toBeNull();
  });
});

describe("YesField blocked", () => {
  it("keeps the button off while another precondition is unmet, even with an exact YES", async () => {
    const onConfirm = vi.fn();
    render(<YesField onConfirm={onConfirm} blocked button="Turn on" />);
    await userEvent.type(screen.getByLabelText(/Type YES/), "YES{Enter}");
    expect(screen.getByRole("button", { name: /Turn on/ })).toBeDisabled();
    expect(onConfirm).not.toHaveBeenCalled();
  });
});

describe("connector credentials are environment-variable names only", () => {
  it("accepts name mappings and rejects values", () => {
    expect(parseEnvLines("Authorization ← $VIDEO_API_AUTH\nDRIFT=TEST_MCP_DRIFT").map)
      .toEqual({ Authorization: "VIDEO_API_AUTH", DRIFT: "TEST_MCP_DRIFT" });
    expect(parseEnvLines("TOKEN = sk-live-123").bad).toEqual(["TOKEN = sk-live-123"]);
    expect(parseEnvLines("Authorization: Bearer abc").bad).toHaveLength(1);
  });
});

describe("LLM amounts never round a real spend to zero", () => {
  it("shows sub-cent spend exactly", async () => {
    const { llmUsd } = await import("../lib/format");
    expect(llmUsd(0)).toBe("0.00");
    expect(llmUsd(0.001085)).toBe("0.001085");
    expect(llmUsd(0.0002679)).toBe("0.0002679");                   // the exact OpenRouter charge
    expect(llmUsd(0.498915)).toBe("0.4989");
    expect(llmUsd(12.5)).toBe("12.50");
  });
});
