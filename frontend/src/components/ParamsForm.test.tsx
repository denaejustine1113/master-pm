import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ParamsForm } from "./ParamsForm";

const params = { units: 60, draft: true, style: { palette: "brand" }, shot_name: "one" };

describe("changing what will be sent", () => {
  it("keeps numbers as numbers and leaves what it can't show untouched", async () => {
    const onSave = vi.fn();
    render(<ParamsForm params={params} busy={false} onSave={onSave} />);
    await userEvent.clear(screen.getByLabelText("Units"));
    await userEvent.click(screen.getByRole("button", { name: "Save the change" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Units has to be a number.");
    expect(onSave).not.toHaveBeenCalled();
    await userEvent.type(screen.getByLabelText("Units"), "40");
    await userEvent.type(screen.getByLabelText("Shot name"), " more");
    await userEvent.click(screen.getByLabelText("Draft"));
    await userEvent.click(screen.getByRole("button", { name: "Save the change" }));
    expect(onSave).toHaveBeenCalledWith({ units: 40, draft: false, style: { palette: "brand" }, shot_name: "one more" });
  });
  it("carries typed changes into the raw view and refuses broken data", async () => {
    const onSave = vi.fn();
    render(<ParamsForm params={params} busy={false} onSave={onSave} />);
    await userEvent.clear(screen.getByLabelText("Units"));
    await userEvent.type(screen.getByLabelText("Units"), "7");
    await userEvent.click(screen.getByRole("button", { name: "Edit the raw data" }));
    const raw = screen.getByLabelText("Raw data (JSON)");
    expect(JSON.parse((raw as HTMLTextAreaElement).value)).toEqual({ ...params, units: 7 });
    await userEvent.clear(raw);
    await userEvent.type(raw, "nope");
    await userEvent.click(screen.getByRole("button", { name: "Save the change" }));
    expect(screen.getByRole("alert")).toHaveTextContent("isn’t valid JSON");
    expect(onSave).not.toHaveBeenCalled();
  });
});
