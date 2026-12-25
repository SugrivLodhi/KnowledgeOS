import { expect, test, type Page } from "@playwright/test";

/**
 * End-to-end journey against the docker compose stack (AI_PROVIDER=fake):
 * register → knowledge base → upload → ingestion ready → chat with citation →
 * agent run paused for approval → approve → MCP discovery → usage dashboard → audit log.
 */
test.describe.configure({ mode: "serial" });

const stamp = Date.now();
const email = `e2e-${stamp}@example.com`;
const password = "E2ePassword1";

const POLICY = `# Annual leave policy

Full-time employees receive 25 days of paid annual leave per calendar year.
Up to 5 unused days may be carried over into the next year with manager approval.

## Sick leave

A medical certificate is required for absences longer than 3 consecutive working days.
`;

let page: Page;

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage();
});
test.afterAll(async () => {
  await page.close();
});

test("register a new organization", async () => {
  await page.goto("/register");
  await page.getByLabel("Full name").fill("E2E Tester");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByLabel("Organization name").fill(`E2E Org ${stamp}`);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/dashboard/);
});

test("unauthenticated deep links redirect to login and back", async ({ browser }) => {
  const anon = await browser.newPage();
  await anon.goto("/knowledge");
  await expect(anon).toHaveURL(/\/login\?next=%2Fknowledge/);
  await anon.close();
});

test("create a knowledge base and ingest a document", async () => {
  await page.goto("/knowledge");
  await page.getByRole("button", { name: "New knowledge base" }).click();
  await page.getByLabel("Name").fill("HR Policies");
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page).toHaveURL(/\/knowledge\/[0-9a-f-]{36}/);
  await page.getByTestId("file-input").setInputFiles({
    name: "hr-leave-policy.md",
    mimeType: "text/markdown",
    buffer: Buffer.from(POLICY),
  });
  const row = page.getByRole("row", { name: /hr-leave-policy\.md/ });
  await expect(row).toBeVisible();
  await expect(row.getByText("ready")).toBeVisible({ timeout: 60_000 });
});

test("rejects unsupported uploads client-side", async () => {
  await page
    .getByTestId("file-input")
    .setInputFiles({ name: "payload.exe", mimeType: "application/octet-stream", buffer: Buffer.from("MZ") });
  await expect(page.getByText(/payload\.exe: unsupported file type/)).toBeVisible();
});

async function createAssistant(name: string, mode: "chat" | "agent") {
  await page.goto("/assistants/new");
  await page.getByLabel("Name", { exact: true }).fill(name);
  await page.getByLabel("Mode", { exact: true }).selectOption(mode);
  await page.getByLabel(/HR Policies/).check();
  if (mode === "agent") {
    const row = page.locator("div.rounded-md.border", {
      has: page.getByRole("checkbox", { name: "knowledge_search", exact: true }),
    });
    await row.getByRole("checkbox", { name: "knowledge_search", exact: true }).check();
    await row.getByRole("checkbox", { name: "Require approval" }).check();
  }
  await page.getByRole("button", { name: "Create assistant" }).click();
  await expect(page).toHaveURL(/\/assistants\/[0-9a-f-]{36}/);
  await page.getByRole("button", { name: "Start chat" }).click();
  await expect(page).toHaveURL(/\/chat\/[0-9a-f-]{36}/);
}

test("chat answers with a clickable citation", async () => {
  await createAssistant("HR Helper", "chat");
  await page
    .getByRole("textbox", { name: "Message" })
    .fill("How many days of annual leave do employees get?");
  await page.getByRole("button", { name: "Send" }).click();
  const chip = page.getByRole("button", { name: /Source 1: hr-leave-policy\.md/ }).first();
  await expect(chip).toBeVisible({ timeout: 30_000 });
  await chip.click();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toContainText("hr-leave-policy.md");
  await expect(drawer).toContainText("25 days");
  await page.keyboard.press("Escape");
});

test("agent run pauses for approval and resumes when approved", async () => {
  await createAssistant("HR Agent", "agent");
  await page.getByRole("textbox", { name: "Message" }).fill("Search the policy for the sick leave rules");
  await page.getByRole("button", { name: "Send" }).click();
  const card = page
    .getByRole("region", { name: "Approval required" })
    .or(page.getByLabel("Approval required"));
  await expect(card.first()).toBeVisible({ timeout: 30_000 });
  await expect(card.first()).toContainText("knowledge_search");
  await card.first().getByRole("button", { name: "Approve" }).click();
  await expect(card).toHaveCount(0, { timeout: 60_000 });
  await page.goto("/agents");
  const run = page.getByRole("row", { name: /sick leave rules/ });
  await expect(run.getByText("completed", { exact: true })).toBeVisible({ timeout: 30_000 });
});

test("MCP server discovery keeps tools disabled until enabled", async () => {
  await page.goto("/integrations");
  await page.getByRole("button", { name: "Add MCP server" }).click();
  await page.getByLabel("Name").fill("Utilities");
  await page.getByLabel("URL").fill("http://mcp-utilities:8765/mcp");
  await page.getByLabel("Secret").fill("Bearer dev-mcp-token");
  await page.getByRole("button", { name: "Register server" }).click();
  await page.getByRole("button", { name: "Discover tools" }).click();
  await expect(page.getByText("calculate", { exact: true })).toBeVisible({ timeout: 30_000 });
  const toggle = page.locator("tr", { hasText: "calculate" }).getByLabel("Disabled");
  await expect(toggle).not.toBeChecked();
  // click(), not check(): the label flips to "Enabled" on click, so check()'s re-query of the
  // "Disabled" locator races the re-render. The next assertion verifies the new state.
  await toggle.click();
  await expect(page.locator("tr", { hasText: "calculate" }).getByLabel("Enabled")).toBeChecked();
});

test("usage dashboard and audit log reflect activity", async () => {
  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "Usage & activity" })).toBeVisible();
  await expect(page.getByText("Tokens per day")).toBeVisible();
  await expect(page.getByText("No usage recorded in this period.")).toHaveCount(0);
  await expect(page.getByRole("img", { name: /Bar chart of tokens per day/ })).toBeVisible();
  await page.goto("/audit");
  await page.getByLabel("Filter by action").fill("document.");
  await expect(page.getByText("document.upload").first()).toBeVisible();
});
