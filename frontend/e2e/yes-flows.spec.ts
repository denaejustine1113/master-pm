import { expect, test } from "@playwright/test";

const P = "/p/aurora-launch";

test("approval card: typed YES gates approve, then Execute once", async ({ page }) => {
  await page.goto(`${P}/approvals`);
  const card = page.locator("article.acard.awaiting").first();
  await expect(card.getByText("DRY RUN")).toBeVisible();
  const input = card.getByLabel(/Type YES to approve/);
  const approve = card.getByRole("button", { name: /^Approve$/ });
  await expect(approve).toBeDisabled();
  for (const wrong of ["yes", "YES ", "Yes"]) {
    await input.fill(wrong);
    await expect(approve).toBeDisabled();
    await input.press("Enter");                      // Enter must not submit unless exact
    await expect(card.getByText("awaiting_approval")).toBeVisible();
  }
  await input.fill("YES");
  await expect(approve).toBeEnabled();
  await approve.click();
  const execute = page.getByRole("button", { name: /Execute once/ });
  await expect(execute).toBeVisible();
  await expect(page.getByText(/Approval valid until .* single use/)).toBeVisible();
  await execute.click();
  await expect(page.getByText(/spend recorded as simulated USD 6\.00/)).toBeVisible();
});

test("turn decision approve_action works inline with the same rules", async ({ page }) => {
  await page.goto(`${P}/copm`);
  const decision = page.getByRole("group", { name: "The one decision" }).last();
  const btn = decision.getByRole("button", { name: /^Approve$/ });
  await decision.getByLabel(/Type YES/).fill("yes");
  await expect(btn).toBeDisabled();
  await expect(decision.getByText("Case matters: type YES in capitals.")).toBeVisible();
  await decision.getByLabel(/Type YES/).fill("YES");
  await btn.click();
  await expect(page.getByText("1 awaiting YES")).toHaveCount(0);
});

test("gate approve stays disabled while the gate is not READY", async ({ page }) => {
  await page.goto(`${P}/gates`);
  const g2 = page.locator("section#G2");
  await expect(g2.getByText("Not ready", { exact: true })).toBeVisible();
  await expect(g2.getByLabel(/Type YES to pass G2/)).toBeDisabled();
  await expect(g2.getByRole("button", { name: /Pass gate/ })).toBeDisabled();
});

test("every screen renders from the fixtures without console errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  for (const r of ["/", P, `${P}/copm`, `${P}/kickoff`, `${P}/kickoff/findings`, `${P}/kickoff/search`, `${P}/plan`,
    `${P}/gates`, `${P}/approvals`, `${P}/assets`, `${P}/state`, `${P}/connectors`, `${P}/audit`]) {
    await page.goto(r);
    await expect(page.locator("h1").first()).toBeVisible();
  }
  expect(errors).toEqual([]);
});

test("every screen wraps cleanly at phone width (390px)", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const r of ["/", P, `${P}/copm`, `${P}/kickoff`, `${P}/kickoff/findings`, `${P}/plan`, `${P}/gates`, `${P}/approvals`,
    `${P}/assets`, `${P}/state`, `${P}/connectors`, `${P}/audit`]) {
    await page.goto(r);
    await expect(page.locator("h1").first()).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, r).toBeLessThanOrEqual(1);
  }
});
