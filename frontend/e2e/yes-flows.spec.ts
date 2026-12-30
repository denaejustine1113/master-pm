import { expect, test, type Page } from "@playwright/test";

const P = "/p/aurora-launch";

test("approval card: typed YES gates approve, then Execute once", async ({ page }) => {
  await page.goto(`${P}/approvals`);
  const card = page.locator("article.acard.awaiting").first();
  await expect(card.getByText("Practice run")).toBeVisible();
  const input = card.getByLabel(/Type YES to approve/);
  const approve = card.getByRole("button", { name: /^Approve$/ });
  await expect(approve).toBeDisabled();
  for (const wrong of ["yes", "YES ", "Yes"]) {
    await input.fill(wrong);
    await expect(approve).toBeDisabled();
    await input.press("Enter");                      // Enter must not submit unless exact
    await expect(card.getByText("waiting for your OK")).toBeVisible();
  }
  await input.fill("YES");
  await expect(approve).toBeEnabled();
  await approve.click();
  const execute = page.getByRole("button", { name: /Run it now/ });
  await expect(execute).toBeVisible();
  await expect(page.getByText(/It’s good until .* for one run/)).toBeVisible();
  await execute.click();
  await expect(page.getByText(/\$6\.00 of pretend spending/)).toBeVisible();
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
  await expect(page.getByRole("link", { name: /^Needs your OK/ })).toHaveText(/Needs your OK1$/);        // only the job's test batch is left
});

test("gate approve stays disabled while the gate is not READY", async ({ page }) => {
  await page.goto(`${P}/gates`);
  const g2 = page.locator("section#G2");
  await expect(g2.getByText("Not ready yet", { exact: true })).toBeVisible();
  await expect(g2.getByLabel(/Type YES to pass it/)).toBeDisabled();
  await expect(g2.getByRole("button", { name: /Pass this checkpoint/ })).toBeDisabled();
});

test("every screen renders from the fixtures without console errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  for (const r of ["/", "/import", P, `${P}/build`, `${P}/build/P1`, `${P}/build/P2`, `${P}/running`, `${P}/copm`, `${P}/kickoff`, `${P}/kickoff/findings`, `${P}/kickoff/search`, `${P}/plan`,
    `${P}/plan/build`, `${P}/assignments`, `${P}/assignments/M4.2`, `${P}/gates`, `${P}/approvals`, `${P}/assets`, `${P}/state`, `${P}/settings`, `${P}/connectors`, `${P}/brain`, `${P}/jobs`, `${P}/jobs?new=`, `${P}/jobs?job=job_297b5d79d56b`, `${P}/audit`]) {
    await page.goto(r);
    await expect(page.locator("h1").first()).toBeVisible();
  }
  expect(errors).toEqual([]);
});

test("every screen wraps cleanly at phone width (390px)", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const r of ["/", "/import", P, `${P}/build`, `${P}/build/P1`, `${P}/build/P2`, `${P}/running`, `${P}/copm`, `${P}/kickoff`, `${P}/kickoff/findings`, `${P}/plan`, `${P}/plan/build`, `${P}/assignments`, `${P}/assignments/M4.2`, `${P}/gates`, `${P}/approvals`,
    `${P}/assets`, `${P}/state`, `${P}/settings`, `${P}/connectors`, `${P}/brain`, `${P}/jobs`, `${P}/jobs?new=`, `${P}/jobs?job=job_297b5d79d56b`, `${P}/audit`]) {
    await page.goto(r);
    await expect(page.locator("h1").first()).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, r).toBeLessThanOrEqual(1);
  }
});

test("brain: Turn on needs a budget above 0 and an exact YES; off needs no YES", async ({ page }) => {
  await page.goto(`${P}/brain`);
  await expect(page.getByRole("heading", { name: "Claude", level: 1 })).toBeVisible();
  const budget = page.getByLabel("Claude’s limit (USD)");
  const yes = page.getByLabel("Type YES to turn it on");
  const on = page.getByRole("button", { name: /Turn on/ });
  await budget.fill("0");
  await yes.fill("YES");
  await expect(on).toBeDisabled();                       // exact YES but no budget
  await yes.press("Enter");
  await expect(page.getByRole("button", { name: /Turn off/ })).toHaveCount(0);
  await budget.fill("5");
  await yes.fill("yes");
  await expect(on).toBeDisabled();
  await page.locator("label.model-opt", { hasText: "claude-haiku-5-5" }).click();
  await expect(page.getByRole("radio", { name: /claude-haiku-5-5/ })).toBeChecked();
  await yes.fill("YES");
  await on.click();
  await expect(page.getByRole("button", { name: /Turn off/ })).toBeVisible();
  await expect(page.getByText("on · claude-haiku-5-5")).toBeVisible();
  await expect(page.getByLabel("Claude’s money", { exact: true }).first()).toBeVisible();   // its own line in the menu
  await page.getByRole("button", { name: /Turn off/ }).click();
  await expect(on).toBeVisible();
});

test("brain reply, Why and brain findings render as advisory", async ({ page }) => {
  await page.goto(`${P}/brain`);
  await expect(page.getByLabel("Claude reply (advisory)")).toBeVisible();
  const why = page.getByRole("button", { name: "Why" });
  await expect(why).toHaveAttribute("aria-expanded", "false");
  await why.click();
  await expect(why).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByText("from Claude").first()).toBeVisible();
  await expect(page.getByText(/Finished · added/)).toBeVisible();
});

test("connectors: stdio register asks for YES with the exact command; classify pre-selects the suggestion", async ({ page }) => {
  await page.goto(`${P}/connectors`);
  await expect(page.getByText(/3 tools to sort · blocked until then/)).toBeVisible();
  const reg = page.locator("#register");
  await reg.getByLabel("Name", { exact: true }).fill("Local echo");
  await reg.getByLabel("Command").fill("python");
  await reg.getByLabel("Its options").fill("/srv/echo.py");
  await reg.getByLabel(/Environment variables/).fill("TOKEN = sk-live-123");
  await reg.getByRole("button", { name: /^Add it$/ }).click();
  await expect(reg.getByText(/environment-variable names only/)).toBeVisible();      // values are refused locally
  await reg.getByLabel(/Environment variables/).fill("TOKEN ← $ECHO_TOKEN");
  await reg.getByRole("button", { name: /^Add it$/ }).click();
  await expect(reg.getByText("This runs a program on Co-PM’s own computer")).toBeVisible();
  await expect(reg.getByText("python /srv/echo.py", { exact: true })).toBeVisible();
  const btn = reg.getByRole("button", { name: /^Add it$/ });
  await reg.getByLabel("Type YES to add it").fill("YES ");
  await expect(btn).toBeDisabled();
  await reg.getByLabel("Type YES to add it").fill("YES");
  await btn.click();
  await expect(page.getByRole("heading", { name: "Local echo" })).toBeVisible();

  const render = page.getByRole("row", { name: /render/ });
  await render.getByRole("button", { name: "Sort it" }).click();
  const form = page.locator("section.classify");
  await expect(form.getByRole("radio", { name: /sends work out/ })).toBeChecked();         // pre-selected, not applied
  await expect(render.getByText("not sorted yet · blocked")).toBeVisible();
  await form.getByRole("button", { name: /^Save$/ }).click();
  await expect(page.getByText(/2 tools to sort/).first()).toBeVisible();
});

test("end-state cards: superseded links forward, rejected shows the reason, failed offers a retry that needs a new YES", async ({ page }) => {
  await page.goto(`${P}/approvals`);
  await expect(page.getByRole("link", { name: /Replaced by a newer card/ })).toBeVisible();
  await expect(page.getByText(/Its YES no longer applies/)).toBeVisible();
  await expect(page.getByText("“prompt needs the brand palette”")).toBeVisible();
  await expect(page.getByText(/to this: .*Units 60 → 40/)).toBeVisible();
  await expect(page.getByText(/Tried again 1 of 3 times/)).toBeVisible();
  await page.getByRole("button", { name: /Try again \(needs a new YES\)/ }).click();
  await expect(page.getByRole("heading", { name: "3 things need your OK" })).toBeVisible();
});

test("single owner: sign out, wrong password is refused, sign in returns to the same screen", async ({ page }) => {
  await page.goto(`${P}/approvals`);
  await page.getByRole("link", { name: "Settings" }).click();
  await page.getByRole("button", { name: /Sign out/ }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await page.goto(`${P}/gates`);                                       // deep link while signed out
  await expect(page).toHaveURL(/\/login\?next=%2Fp%2Faurora-launch%2Fgates/);
  await page.getByLabel("Username").fill("owner");
  await page.getByLabel("Password").fill("not the password");
  await page.getByRole("button", { name: /Sign in/ }).click();
  await expect(page.getByText("Wrong username or password.")).toBeVisible();
  await expect(page.getByLabel("Password")).toHaveValue("");            // never kept after a failure
  await page.getByLabel("Password").fill("fixture-only password");
  await page.getByRole("button", { name: /Sign in/ }).click();
  await expect(page).toHaveURL(/\/p\/aurora-launch\/gates$/);
  await page.getByRole("link", { name: "Settings" }).click();
  await expect(page.getByRole("button", { name: "Sign out (signed in as Owner)" })).toBeVisible();
});

test("kill switch: one click blocks outbound everywhere; allowing it again is a separate, visible step", async ({ page }) => {
  await page.goto(`${P}`);
  await page.getByRole("button", { name: /Stop everything/ }).click();          // no dialog, no typed YES
  const banner = page.getByRole("alert").filter({ hasText: "Everything is stopped" });
  await expect(banner).toBeVisible();
  await expect(banner).toContainText("by owner");
  await expect(page.getByText("Everything is stopped", { exact: true })).toBeVisible();
  await page.getByRole("navigation", { name: "Project" }).getByRole("link", { name: /^Needs your OK/ }).click();
  await expect(page.getByRole("heading", { name: /need(s)? your OK/ })).toBeVisible();
  await expect(banner).toBeVisible();                                          // on every screen
  await banner.getByRole("button", { name: /Turn it back on/ }).click();
  await expect(banner).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Stop everything/ })).toBeVisible();
});

test("Why shows exactly which document excerpts the brain saw", async ({ page }) => {
  await page.goto(`${P}/brain`);                                               // the latest turn with a brain reply
  const why = page.getByRole("button", { name: /^Why/ }).first();
  await expect(why).toContainText("read 1 passage");
  await why.click();
  const seen = page.getByLabel("What Claude saw");
  await expect(seen).toContainText("technical_spec.md");
  await expect(seen).toContainText("/ 6,000 characters");
});

test("asset files: upload shows progress, lists the new version and offers a download", async ({ page }) => {
  await page.goto(`${P}/assets`);
  await page.getByRole("button", { name: "Shot 1" }).first().click();
  const files = page.getByLabel("Asset files");
  await expect(files).toContainText("No files yet");
  await files.locator('input[type="file"]').setInputFiles({ name: "../take 1.wav", mimeType: "audio/wav", buffer: Buffer.alloc(4096, 1) });
  await expect(files).toContainText("v1_.._take_1.wav");
  await expect(files.getByRole("link", { name: /Download v1_/ })).toBeVisible();
});

test("GPU worker: register by URL and token NAME; an asleep worker shows offline and nothing else is affected", async ({ page }) => {
  await page.goto(`${P}/connectors`);
  const reg = page.locator("#register");
  await reg.getByRole("tab", { name: "My graphics computer" }).click();
  await reg.getByLabel("Name", { exact: true }).fill("RTX 4070 box");
  await reg.getByLabel("Worker URL (Tailscale)").fill("http://100.101.102.103:8765");
  await reg.getByLabel(/Token environment variable/).fill("3f9a2c 77b1");               // a value, not a name
  await reg.getByRole("button", { name: /^Add it$/ }).click();
  await expect(reg.getByText(/never the token/)).toBeVisible();
  await reg.getByLabel(/Token environment variable/).fill("");                          // default name
  await reg.getByRole("button", { name: /^Add it$/ }).click();
  await expect(reg.getByText(/always needs your YES/)).toBeVisible();
  const card = page.locator("section.conn", { has: page.getByRole("heading", { name: "RTX 4070 box" }) });
  await expect(card.getByText("your graphics computer")).toBeVisible();
  await expect(card.getByText("token ← $PM_GPU_WORKER_TOKEN")).toBeVisible();
  await expect(card.getByText("off", { exact: true })).toBeVisible();
  await expect(card.getByText(/one you approved waits until it’s back/)).toBeVisible();
  await card.getByRole("button", { name: /Check now/ }).click();
  await expect(card.getByText("off", { exact: true })).toBeVisible();
  await page.goto(`${P}/approvals`);                                                       // the rest still works
  await expect(page.locator("article.acard").first()).toBeVisible();
});

test("jobs: create, test batch, review, run the rest; each run needs its own exact YES", async ({ page }) => {
  await page.goto(`${P}/brain`);
  await page.getByLabel("Type YES to turn it on").fill("YES");
  await page.getByRole("button", { name: /Turn on/ }).click();
  const nav = page.getByRole("navigation", { name: "Project" });
  await nav.getByRole("link", { name: "Plan" }).click();
  await page.getByRole("link", { name: "Big jobs" }).click();
  await page.getByRole("button", { name: "New job" }).click();
  const create = page.getByRole("button", { name: "Create job" });
  await expect(create).toBeDisabled();
  await page.getByLabel("Name", { exact: true }).fill("Summaries");
  await page.getByLabel("What should they do?").fill("Summarize each piece.");
  await page.getByRole("button", { name: "Pasted text" }).click();
  await page.getByRole("textbox", { name: /Pasted text/ }).fill("Alpha\n\nBeta\n\nGamma\nmore");
  await expect(page.getByText("3 pieces so far")).toBeVisible();
  await page.getByLabel(/Test batch size/).fill("2");
  await create.click();
  const run = page.getByRole("button", { name: "Run test batch" });
  await page.getByLabel("Type YES to run the test batch").fill("yes");
  await expect(run).toBeDisabled();
  await page.getByLabel("Type YES to run the test batch").fill("YES");
  await run.click();
  await expect(page.getByText("test batch ready")).toBeVisible();
  await page.getByRole("button", { name: /^Alpha/ }).click();
  await expect(page.getByText("Result for Alpha")).toBeVisible();
  await page.getByLabel("Type YES to run the rest").fill("YES");
  await page.getByRole("button", { name: "Run the rest" }).click();
  await expect(page.getByText("completed", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Stop job" })).toHaveCount(0);
});

test("jobs: agents can't start while the brain is off, and Stop needs no YES", async ({ page }) => {
  await page.goto(`${P}/jobs?job=job_297b5d79d56b`);
  await expect(page.getByText(/The helpers need Claude/)).toBeVisible();
  await page.getByLabel("Type YES to run the rest").fill("YES");
  await expect(page.getByRole("button", { name: "Run the rest" })).toBeDisabled();
  await page.getByRole("button", { name: "Stop job" }).click();
  await expect(page.getByText("stopped", { exact: true })).toBeVisible();
});

test("plan builder: research to directions to a draft plan, with one exact YES and no silent overwrite", async ({ page }) => {
  await page.goto(`${P}/plan/build`);
  await expect(page.getByText(/plan is locked/)).toBeVisible();              // never offered over a locked plan
  await page.goto(`${P}/brain`);                                             // a fresh mock server, plan not loaded yet
  await expect(page.locator("h1").first()).toBeVisible();
  await page.evaluate(() => fetch("/api/projects/aurora-launch/plan/draft", { method: "POST" }));
  await page.evaluate(() => fetch("/api/projects/aurora-launch/brain", { method: "PUT", body: JSON.stringify({ enabled: true, confirmation: "YES", llm_budget: 5 }) }));
  await page.getByRole("link", { name: "Plan", exact: true }).first().click();
  await page.getByRole("link", { name: /Build from what I have/ }).click();
  await page.getByLabel(/I only have research/).check();
  await page.getByRole("button", { name: "See the cost" }).click();
  const go = page.getByRole("button", { name: "Build the plan" });
  await page.getByLabel(/Type YES/).fill("yes");
  await expect(go).toBeDisabled();
  await page.getByLabel(/Type YES/).fill("YES");
  await go.click();
  await expect(page.getByRole("heading", { name: "Pick a direction" })).toBeVisible();
  await expect(page.getByText("How it makes money:")).toHaveCount(2);
  await page.getByLabel(/Something else/).check();
  await expect(page.getByRole("button", { name: "Plan this direction" })).toBeDisabled();
  await page.getByLabel(/A story series/).check();
  await page.getByRole("button", { name: "Plan this direction" }).click();
  const use = page.getByRole("button", { name: "Use this as my draft plan" }).first();      // offered above the plan and again below it
  await expect(page.getByText(/Answer 2 questions on the next page. Each one has suggested answers/)).toBeVisible();
  await expect(use).toBeDisabled();
  await expect(page.getByText("Viewers buy a paid guide")).toBeVisible();
  await page.getByLabel(/Replace my current draft plan/).first().check();
  await use.click();
  await expect(page).toHaveURL(/\/plan$/);

  const asks = page.getByRole("region", { name: "Questions only you can answer" });
  await expect(asks.getByText("2 to answer")).toBeVisible();
  const answer = asks.getByRole("button", { name: "Use this answer" });
  await expect(answer).toBeDisabled();                                       // nothing is answered for you
  await asks.getByLabel(/YouTube first/).check();
  const box = asks.getByRole("textbox", { name: /Your answer/ });
  await box.fill(`${await box.inputValue()} Weekly.`);                       // a suggestion is only a start
  await answer.click();
  await expect(asks.getByText("1 to answer")).toBeVisible();
  await expect(asks.getByText(/Costs at most about \$0.12/)).toBeVisible();   // the cost comes before the click
  await asks.getByRole("button", { name: "Suggest answers" }).click();
  await asks.getByLabel(/Short video first/).check();
  await asks.getByRole("button", { name: "Use this answer" }).click();
  await expect(asks.getByText("all answered")).toBeVisible();
  await asks.getByText("Answered (2)").click();
  await expect(asks.getByText("YouTube first, then cut each episode down for short video. Weekly.")).toBeVisible();
});

/** Open a step, say an outside AI is doing it, and lock its assignment. */
async function assign(page: Page, key: string) {
  await page.locator(`a[href$="/assignments/${key}"]`).first().click();
  const give = page.getByRole("button", { name: "Give it to an outside AI" });
  const save = page.getByRole("button", { name: "Save the instructions" });
  await expect(give.or(save).first()).toBeVisible();
  if (await give.isVisible()) await give.click();
  await expect(save).toBeDisabled();                                        // no finish line, nothing to check against
  await page.getByLabel(/Which AI/).fill("ChatGPT");
  await page.getByLabel("Done when").fill("The document is finished");
  await save.click();
  await expect(page.getByRole("button", { name: "Copy the instructions" })).toHaveCount(0);
  const lock = page.getByRole("button", { name: "Lock the instructions" });
  await page.getByLabel(/Type YES/).fill("yes");
  await expect(lock).toBeDisabled();
  await page.getByLabel(/Type YES/).fill("YES");
  await lock.click();
}

/** A step whose agent did more than it was asked. Returns the step's key. */
async function drifted(page: Page): Promise<string> {
  await page.goto(`${P}/brain`);
  await expect(page.locator("h1").first()).toBeVisible();
  await page.evaluate(() => fetch("/api/projects/aurora-launch/brain", { method: "PUT", body: JSON.stringify({ enabled: true, confirmation: "YES", llm_budget: 5 }) }));
  const key = await page.evaluate(async () => (await (await fetch("/api/projects/aurora-launch/assignments")).json()).steps
    .find((s: { status: string; held: boolean }) => s.status === "todo" && !s.held).key as string);
  await page.getByRole("link", { name: "Plan", exact: true }).click();
  await assign(page, key);
  await expect(page.getByLabel("Instructions text")).toContainText("Do only this step");
  await page.getByLabel(/What did ChatGPT report/).fill("The document is finished. I also started the next step.");
  await page.getByRole("button", { name: "Check it against the instructions" }).click();
  await expect(page.getByText("outside its instructions", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Message to send back")).toContainText("Stop working on the next step");
  return key;
}
const next = (page: Page) => page.getByRole("region", { name: "Do this next" });

test("assignments: drift holds the step at the top everywhere, and finishing it anyway needs a reason", async ({ page }) => {
  const key = await drifted(page);
  for (const [name, h1] of [["Home", /what’s next/], ["Plan", "Your plan"]] as const) {
    await page.getByRole("link", { name, exact: true }).first().click();
    await expect(page.locator("h1").first()).toHaveText(h1);
    await expect(next(page)).toContainText("back on track");
    if (name === "Home") await expect(page.getByRole("region", { name: "Number one goal" })).toContainText("Make money");
  }
  await next(page).getByRole("link", { name: /Go to it/ }).click();
  await expect(page).toHaveURL(new RegExp(`/assignments/${key}$`));
  await expect(page.getByRole("button", { name: "Accept the change" })).toBeDisabled();
  await page.getByRole("button", { name: "Mark this step done" }).click();
  const yes = page.getByRole("button", { name: "Yes, mark it done" });
  await expect(yes).toBeDisabled();
  await page.getByLabel(/Why is it done/).fill("The extra work is harmless");
  await yes.click();
  await expect(page.getByRole("heading", { name: "This step is done" })).toBeVisible();
  await page.getByRole("link", { name: "Back to the plan" }).click();
  await expect(next(page)).not.toContainText("back on track");
});

test("assignments: accepting drift with a reason takes the step off hold and keeps the reason", async ({ page }) => {
  await drifted(page);
  await page.getByLabel(/settle it yourself/).fill("I want that done too");
  await page.getByRole("button", { name: "Accept the change" }).click();
  await expect(page.getByRole("heading", { name: /on hold/ })).toHaveCount(0);
  await expect(page.getByText("I want that done too")).toBeVisible();
  await expect(page.getByRole("button", { name: "Mark this step done" })).toBeVisible();     // accepted isn't finished
});

test("assignments: a late step moves to the top, and its date can be removed", async ({ page }) => {
  await page.goto(`${P}/assignments`);
  await expect(next(page)).toContainText("Say yes or no to");
  const row = page.locator("a.step-link:visible").nth(1);
  const title = await row.locator("strong").innerText();
  await row.click();
  await page.getByLabel("Due date (optional)").fill("2020-01-02");
  await page.getByRole("button", { name: "Set it" }).click();
  await expect(page.getByText("late, was due Jan 2, 2020")).toBeVisible();
  await page.getByRole("link", { name: "Back to the plan" }).click();
  await expect(next(page)).toContainText(title);
  await next(page).getByRole("link", { name: /Go to it/ }).click();
  await page.getByRole("button", { name: "Remove" }).click();
  await page.getByRole("link", { name: "Back to the plan" }).click();
  await expect(next(page)).toContainText("Say yes or no to");
});

test("gates: passing over open steps needs a reason and records them as skipped", async ({ page }) => {
  await page.goto(`${P}/gates`);
  const g2 = page.locator("section#G2");
  await expect(g2.getByText(/earlier steps? still open/)).toBeVisible();
  await expect(page.locator("section#G3").getByText(/still open/)).toHaveCount(0);          // not its turn yet
  await expect(g2.getByLabel(/Why pass it anyway/)).toBeDisabled();
});

test("assignments: a step that can't be undone is held until the steps before it are done", async ({ page }) => {
  await page.goto(`${P}/assignments`);
  await expect(page.getByRole("heading", { name: "Do this next" })).toBeVisible();
  const later = await page.evaluate(async () => (await (await fetch("/api/projects/aurora-launch/assignments")).json()).steps.find((s: { held: boolean }) => s.held).key as string);
  await assign(page, later);
  await expect(page.getByText(/Held back, because this step makes the final work, spends money or can’t be undone/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Copy the instructions" })).toHaveCount(0);
});

test("import: pick a project from an export, add a loose chat, and bring it in", async ({ page }) => {
  const sent: string[][] = [];
  page.on("request", (r) => { if (r.method() === "POST" && r.url().endsWith("/import")) sent.push(r.postDataJSON().items); });
  await page.goto("/");
  await page.getByRole("link", { name: "Bring one in from another AI" }).click();
  await expect(page.getByLabel("Wrap-up request")).toHaveValue(/personas/);
  await page.getByLabel("Zip or files").setInputFiles({ name: "export.zip", mimeType: "application/zip", buffer: Buffer.from("x") });
  await expect(page.getByRole("radio", { name: /Bakery Relaunch/ })).toBeChecked();
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Bakery Relaunch");
  await expect(page.getByLabel(/Pricing/)).not.toBeChecked();            // the export doesn't say it belongs here
  await page.getByLabel("Find a chat").fill("pric");
  await expect(page.getByLabel(/Holiday/)).toHaveCount(0);
  await page.getByLabel(/Pricing/).check();
  await page.getByLabel(/menu\.md/).uncheck();
  await page.getByRole("button", { name: "Import 3 items" }).click();
  await expect(page.getByText("3 items added.")).toBeVisible();
  expect(sent).toEqual([["i1", "i3", "i5"]]);
  await page.getByRole("button", { name: "Import another from this upload" }).click();
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Garden Plan");
});

test("a file can be edited, replaced and deleted, and a note needs no file", async ({ page }) => {
  await page.goto(`${P}/kickoff`);
  await page.getByRole("button", { name: "Edit creative_brief.md" }).click();
  const dialog = page.getByRole("dialog");
  const save = dialog.getByRole("button", { name: "Save changes" });
  await expect(save).toBeDisabled();                              // nothing changed yet
  await dialog.getByLabel("Text").fill("# Brief\n\nThe corrected version.");
  await page.mouse.click(5, 5);                                   // a stray click outside doesn't lose what was typed
  await page.keyboard.press("Escape");
  await expect(dialog.getByLabel("Text")).toHaveValue(/corrected/);
  await save.click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("creative_brief.md was saved.")).toBeVisible();
  await page.getByRole("button", { name: "Edit creative_brief.md" }).click();
  await expect(dialog.getByLabel("Text")).toHaveValue(/corrected/);
  await dialog.getByRole("button", { name: "Cancel" }).click();

  await page.getByLabel("New version of creative_brief.md").setInputFiles({ name: "brief-v2.md", mimeType: "text/markdown", buffer: Buffer.from("New brief") });
  await expect(page.getByText("creative_brief.md was replaced with brief-v2.md.")).toBeVisible();

  await page.getByRole("button", { name: "Write a note" }).click();
  await dialog.getByLabel("Title").fill("Scerena");
  await dialog.getByLabel("Text").fill("Nearly all platinum hair.");
  await dialog.getByRole("button", { name: "Save note" }).click();
  await expect(page.getByRole("button", { name: "Edit Scerena.md" })).toBeVisible();

  await page.getByRole("button", { name: "Delete Scerena.md" }).click();
  await dialog.getByRole("button", { name: "Keep it" }).click();
  await expect(page.getByRole("button", { name: "Edit Scerena.md" })).toBeVisible();
  await page.getByRole("button", { name: "Delete Scerena.md" }).click();
  await dialog.getByRole("button", { name: "Delete file" }).click();
  await expect(page.getByText("Scerena.md was deleted.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Edit Scerena.md" })).toHaveCount(0);
});

test("menu: every page can be reached by clicking, starting from Home", async ({ page }) => {
  await page.goto(P);
  const menu = page.getByRole("navigation", { name: "Project" });
  const tab = (name: string) => page.getByRole("navigation", { name: "In this section" }).getByRole("link", { name });
  const h1 = page.locator("h1").first();
  await menu.getByRole("link", { name: "Plan" }).click();
  for (const name of ["Checkpoints", "Big jobs"]) { await tab(name).click(); await expect(h1).toHaveText(name); }
  await tab("Steps").click();
  await page.getByRole("link", { name: "Change the plan" }).click();
  await expect(page.getByLabel("Owner of M3.1")).toBeVisible();
  await menu.getByRole("link", { name: "Files" }).click();
  for (const [name, title] of [["Questions", /Questions/], ["What Co-PM goes by", /goes by/], ["Pictures, video and voice", /Pictures/], ["Search", /Search/]] as const) {
    await tab(name).click(); await expect(h1).toHaveText(title);
  }
  await menu.getByRole("link", { name: "Needs your OK" }).click();
  await expect(h1).toHaveText("2 things need your OK");
  await page.getByRole("link", { name: "Read the results" }).click();
  await expect(page.getByLabel("Type YES to run the rest")).toBeVisible();
  await page.getByRole("link", { name: "Settings" }).click();
  for (const [open, title] of [["Claude", "Claude"], ["Connected tools", "Connected tools"], ["Full history", "Full history"]]) {
    await page.getByRole("link", { name: `Open ${open}` }).click(); await expect(h1).toHaveText(title);
    await page.getByRole("link", { name: "Back to Settings" }).click();
  }
  await page.getByRole("link", { name: "All projects" }).click();
  await expect(h1).toHaveText("What do you want to work on?");
});

test("approval card: a change is made in plain fields and needs a new YES", async ({ page }) => {
  await page.goto(`${P}/approvals`);
  const card = page.locator("article.acard.awaiting").first();
  await card.getByRole("button", { name: "Change it" }).click();
  await card.getByLabel("Units").fill("30");
  await card.getByRole("button", { name: "Save the change" }).click();
  await expect(page.getByText(/Units 60 → 30/)).toBeVisible();
  await expect(page.locator("article.acard.awaiting").first().getByRole("button", { name: /^Approve$/ })).toBeDisabled();
});

test("home: the chat shows what you asked, and older messages stay one click away", async ({ page }) => {
  await page.goto(P);
  await page.getByRole("button", { name: "How’s the money?" }).click();
  await expect(page.locator(".bubble").last()).toHaveText("How’s the money?");
  await expect(page.getByLabel("Answer from Co-PM").last().getByText(/limit is|Budget/).first()).toBeVisible();
  await page.getByRole("button", { name: /Show earlier messages/ }).click();
  await page.locator(".turn-collapsed").first().click();
  await expect(page.getByLabel("Answer from Co-PM")).toHaveCount(2);
  await page.getByText("See the whole project at once").click();
  await expect(page.getByText("Pretend spending in practice runs")).toBeVisible();
});

test("build it: fix a part, test it, join, try the whole thing, then turn it on with an exact YES", async ({ page }) => {
  await page.goto(`${P}/plan`);
  await page.getByRole("link", { name: "Build it" }).first().click();
  const writer = page.locator("li.part-row", { hasText: "Writer" });
  await expect(writer.getByText("Needs a fix")).toBeVisible();
  await writer.getByRole("link", { name: "Writer" }).click();
  await expect(page.getByLabel("The fix")).toContainText("Post 3 uses a real name.");
  await page.getByRole("button", { name: "Paste a new report" }).click();
  await page.getByLabel(/What did ChatGPT make/).fill("Post 3 has no names now.");
  await page.getByRole("button", { name: "Save version 2" }).click();
  await page.getByRole("button", { name: /^Passed ?: Follows/ }).click();
  await page.getByRole("button", { name: /^Passed ?: Never uses/ }).click();
  await page.getByRole("button", { name: "Yes, it’s good" }).click();
  await page.getByRole("link", { name: "Picture maker" }).click();
  await page.getByLabel(/What did A picture AI make/).fill("5 pictures in the shared folder.");
  await page.getByRole("button", { name: "Save version 1" }).click();
  await page.getByRole("button", { name: /^Passed ?: The picture/ }).click();
  await page.getByRole("button", { name: "Yes, it’s good" }).click();
  await page.getByRole("button", { name: "They’re joined and it works" }).click();
  await page.getByRole("link", { name: "Back to all the parts" }).click();
  await page.getByRole("button", { name: "Start a tryout" }).click();
  await page.getByLabel(/What did you do with the whole thing/).fill("Made a week of posts");
  await page.getByRole("button", { name: "It worked" }).click();
  await page.getByLabel("Type YES to turn it on").fill("yes");
  await expect(page.getByRole("button", { name: "Turn it on" })).toBeDisabled();
  await page.getByLabel("Type YES to turn it on").fill("YES");
  await page.getByRole("button", { name: "Turn it on" }).click();
  await expect(page.getByRole("heading", { name: "It’s on" })).toBeVisible();
});

test("build it: add a part, move it, change a rule, remove a part", async ({ page }) => {
  await page.goto(`${P}/build`);
  await page.getByRole("button", { name: "Take them from my plan" }).click();
  await page.getByRole("button", { name: "Add 1 part" }).click();
  await page.getByRole("button", { name: "Change the order" }).click();
  await page.getByRole("button", { name: "Move Scheduler up" }).click();
  await expect(page.locator("li.part-row").nth(1)).toContainText("Scheduler");
  await page.getByRole("button", { name: "Done moving" }).click();
  const rules = page.getByRole("region", { name: "What can happen without you?" });
  await rules.getByRole("button", { name: "Change" }).click();
  await rules.getByLabel("Rule: Publish, post or send anything").selectOption("never");
  await rules.getByRole("button", { name: "Done" }).click();
  await expect(rules.locator("li", { hasText: "Publish" }).getByText("Never")).toBeVisible();
  await page.getByRole("link", { name: "Scheduler" }).click();
  await page.getByRole("button", { name: "Remove this part" }).click();
  await page.getByRole("button", { name: "Yes, remove it" }).click();
  await expect(page.locator("li.part-row")).toHaveCount(2);
});

test("keep it running: waits until the project is finished", async ({ page }) => {
  await page.goto(`${P}/running`);
  await expect(page.getByText(/This starts when the project is finished/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Start this routine" })).toBeDisabled();
});

test("chat: a change shows before and after, waits for yes, and can be undone", async ({ page }) => {
  await page.goto(`${P}/brain`);
  await page.getByLabel("Claude’s limit (USD)").fill("5");
  await page.getByLabel(/Type YES/).fill("YES");
  await page.getByRole("button", { name: /Turn on/ }).click();
  await expect(page.getByRole("button", { name: /Turn off/ })).toBeVisible();
  await page.getByRole("link", { name: "Home", exact: true }).click();
  await page.getByLabel("Message Co-PM").fill("Change the launch to May");
  await page.getByRole("button", { name: "Send" }).click();
  const card = page.getByRole("region", { name: "What will change" });
  await expect(card).toContainText("April 2027");
  await expect(card).toContainText("May 2027");
  await card.getByRole("button", { name: "Yes, change it" }).click();
  await card.getByRole("button", { name: "Undo" }).click();
  await expect(card.getByText(/back the way it was/)).toBeVisible();
});
