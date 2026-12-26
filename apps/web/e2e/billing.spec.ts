import { expect, test, type Page } from "@playwright/test";

/**
 * Billing journey with the simulated Razorpay gateway (no real API, no money):
 * trial banner → declined payment → successful payment → invoice → cancel at period end → resume.
 * Renewals, failed renewals and grace expiry are covered by the API tests (tests/integration/test_billing.py).
 */
test.describe.configure({ mode: "serial" });

const stamp = Date.now();
let page: Page;

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage();
  await page.goto("/register");
  await page.getByLabel("Full name").fill("Billing Tester");
  await page.getByLabel("Work email").fill(`billing-${stamp}@example.com`);
  await page.getByLabel("Password").fill("E2ePassword1");
  await page.getByLabel("Organization name").fill(`Billing Org ${stamp}`);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/dashboard/);
});
test.afterAll(async () => {
  await page.close();
});

test("new organizations start on a Business trial", async () => {
  await expect(page.getByText(/Business trial: 14 days left/)).toBeVisible();
  await page.getByRole("link", { name: "Plan & billing" }).first().click();
  await expect(page).toHaveURL(/\/billing$/);
  await expect(page.getByText("Test mode.", { exact: false })).toBeVisible();
  await expect(page.getByText("Trial", { exact: true })).toBeVisible();
});

test("a declined payment changes nothing, a retry succeeds and issues an invoice", async () => {
  await page.getByRole("button", { name: "Choose Starter" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("TEST MODE (simulated).")).toBeVisible();
  await expect(dialog.getByText("₹3,538.82").first()).toBeVisible(); // ₹2,999 + 18% GST
  await dialog.getByRole("button", { name: "Simulate failure" }).click();
  await expect(dialog.getByRole("alert")).toContainText("declined");
  await dialog.getByRole("radio", { name: "UPI" }).click();
  await dialog.getByRole("button", { name: /^Pay / }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText("Payment received: Starter is active")).toBeVisible();
  await expect(page.getByText("Active", { exact: true })).toBeVisible();
  const invoice = page.getByRole("link", { name: /^KOS-\d{4}-\d{6}$/ });
  await expect(invoice).toHaveCount(1);
  await invoice.click();
  await expect(page.getByText("Tax invoice")).toBeVisible();
  await expect(page.getByText("Starter plan, monthly")).toBeVisible();
  await expect(page.getByRole("article").getByText("₹3,538.82")).toBeVisible();
});

test("cancel at the end of the period, then keep the plan", async () => {
  await page.goto("/billing");
  page.once("dialog", (d) => void d.accept());
  await page.getByRole("button", { name: "Cancel subscription" }).click();
  await expect(page.getByText(/Cancelled: Starter stays active until/)).toBeVisible();
  await page.getByRole("button", { name: "Keep current plan" }).click();
  await expect(page.getByText(/Renews/)).toBeVisible();
});
