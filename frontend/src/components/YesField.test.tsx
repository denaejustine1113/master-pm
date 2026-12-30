import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { YesField } from "./YesField";

describe("YesField (spec §6.1)", () => {
  it("is disabled until the value is exactly YES and sends exactly what was typed", async () => {
    const onConfirm = vi.fn().mockResolvedValue(undefined);
    render(<YesField onConfirm={onConfirm} />);
    const input = screen.getByLabelText(/Type YES/);
    const btn = screen.getByRole("button", { name: /Approve/ });
    expect(btn).toBeDisabled();
    expect(screen.getByText("In capitals. Nothing happens until you type it.")).toBeInTheDocument();
    await userEvent.type(input, "yes");
    expect(btn).toBeDisabled();
    expect(screen.getByText("Case matters: type YES in capitals.")).toBeInTheDocument();
    await userEvent.clear(input);
    await userEvent.type(input, "YES ");
    expect(btn).toBeDisabled();
    await userEvent.clear(input);
    await userEvent.type(input, "YE");
    expect(screen.getByText("Type YES to go ahead.")).toBeInTheDocument();
    await userEvent.type(input, "S");
    expect(btn).toBeEnabled();
    expect(screen.getByText("Ready. This covers this one thing, once.")).toBeInTheDocument();
    await userEvent.click(btn);
    expect(onConfirm).toHaveBeenCalledWith("YES");
    expect(input).toHaveValue("");
  });

  it("Enter submits only when the value is exact", async () => {
    const onConfirm = vi.fn().mockResolvedValue(undefined);
    render(<YesField onConfirm={onConfirm} />);
    const input = screen.getByLabelText(/Type YES/);
    await userEvent.type(input, "Yes{Enter}");
    expect(onConfirm).not.toHaveBeenCalled();
    await userEvent.clear(input);
    await userEvent.type(input, "YES{Enter}");
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("keeps the value when the server refuses", async () => {
    const onConfirm = vi.fn().mockRejectedValue(new Error("409"));
    render(<YesField onConfirm={onConfirm} />);
    const input = screen.getByLabelText(/Type YES/);
    await userEvent.type(input, "YES{Enter}");
    expect(input).toHaveValue("YES");
  });
});
