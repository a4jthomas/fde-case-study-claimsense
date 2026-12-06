import { expect, test, type Page } from "@playwright/test";
import { e2e } from "./state";

async function submitKey(page: Page, key: string) {
  await page.goto("/login");
  await page.getByLabel("API key").fill(key);
  await page.getByRole("button", { name: "Sign in" }).click();
}

// Signs in and waits until the session cookie is set (the queue has loaded), so a following goto cannot race it.
async function signIn(page: Page, key: string) {
  await submitKey(page, key);
  await page.waitForURL((u) => !u.pathname.startsWith("/login"));
  await expect(page.getByRole("heading", { name: "Claims queue" })).toBeVisible();
}

test.describe("signing in", () => {
  test("an unauthenticated visit goes to the login page", async ({ page }) => {
    await page.goto("/");
    await expect(page).toHaveURL(/\/login/);
    await page.goto("/claims/CLM-2024-1800");
    await expect(page).toHaveURL(/\/login/);
  });

  test("a wrong key is refused with a message and no session", async ({ page }) => {
    await submitKey(page, "clmsn_not-a-real-key");
    await expect(page.getByText("That key was not recognised.")).toBeVisible();
    await page.goto("/");
    await expect(page).toHaveURL(/\/login/);
  });

  test("the key is never exposed to browser scripts", async ({ page, context }) => {
    const { keys } = e2e();
    await signIn(page, keys.ALICE);
    await expect(page.getByRole("heading", { name: "Claims queue" })).toBeVisible();
    expect(await page.evaluate(() => document.cookie)).not.toContain("cs_key"); // httpOnly: invisible to JS
    const cookie = (await context.cookies()).find((c) => c.name === "cs_key");
    expect(cookie?.httpOnly).toBe(true);
    expect(await page.content()).not.toContain(keys.ALICE);
  });

  test("signing out ends the session", async ({ page }) => {
    const { keys } = e2e();
    await signIn(page, keys.ALICE);
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/login/);
    await page.goto("/");
    await expect(page).toHaveURL(/\/login/);
  });
});

test.describe("the queue is scoped by key", () => {
  test("an adjuster sees only their own claims", async ({ page }) => {
    const { keys, claims } = e2e();
    await signIn(page, keys.ALICE);
    await expect(page.getByText(`Claims assigned to alice.`)).toBeVisible();
    for (const id of claims.ALICE) await expect(page.getByRole("link", { name: id })).toBeVisible();
    for (const id of claims.BOB) await expect(page.getByRole("link", { name: id })).toHaveCount(0);
  });

  test("a lead sees every claim", async ({ page }) => {
    const { keys, claims } = e2e();
    await signIn(page, keys.LEAD);
    await expect(page.getByText("All claims.")).toBeVisible();
    await expect(page.getByRole("link", { name: claims.ALICE[0] })).toBeVisible();
    await expect(page.getByRole("link", { name: claims.BOB[0] })).toBeVisible();
  });

  test("the queue shows what the agent recommended", async ({ page }) => {
    const { keys } = e2e();
    await signIn(page, keys.ALICE);
    const auto = page.getByRole("row", { name: /CLM-2024-1800/ });
    await expect(auto.getByText("Auto-approve")).toBeVisible();
    const review = page.getByRole("row", { name: /CLM-2024-2092/ });
    await expect(review.getByText("Adjuster review")).toBeVisible();
    await expect(review.getByText("held")).toBeVisible(); // no payment shown for a held claim
    await expect(page.getByRole("row", { name: /CLM-2024-3041/ }).getByText("Not triaged")).toBeVisible();
  });
});

test.describe("the claim page", () => {
  test("shows the recommendation with its policy citation", async ({ page }) => {
    const { keys } = e2e();
    await signIn(page, keys.ALICE);
    await page.goto("/claims/CLM-2024-1800");
    await expect(page.getByText("Agent recommendation")).toBeVisible();
    await expect(page.getByText("POL-TXA-88000 §collision", { exact: false }).first()).toBeVisible();
    await expect(page.getByText("within authority")).toBeVisible();
    await expect(page.getByRole("button", { name: "Approve" })).toBeVisible();
  });

  test("says so when the agent has not triaged a claim", async ({ page }) => {
    const { keys } = e2e();
    await signIn(page, keys.ALICE);
    await page.goto("/claims/CLM-2024-3041");
    await expect(page.getByText("The agent has not recorded a result for this claim.")).toBeVisible();
  });

  test("another adjuster's claim is refused", async ({ page }) => {
    const { keys } = e2e();
    await signIn(page, keys.BOB);
    await page.goto("/claims/CLM-2024-1800");
    await expect(page.getByText("This claim is not assigned to you.")).toBeVisible();
    await expect(page.getByText("Agent recommendation")).toHaveCount(0);
  });

  test("a claim that does not exist is a 404 page", async ({ page }) => {
    const { keys } = e2e();
    await signIn(page, keys.ALICE);
    await page.goto("/claims/CLM-NOPE");
    await expect(page.getByText("That claim does not exist.")).toBeVisible();
  });
});

test.describe("an agent key", () => {
  test("can read but is not offered a decision form", async ({ page }) => {
    const { keys } = e2e();
    await signIn(page, keys.ALICE_AGENT);
    await page.goto("/claims/CLM-2024-1800");
    await expect(page.getByText("Agent recommendation")).toBeVisible();
    await expect(page.getByText(/This is an agent key/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Deny" })).toHaveCount(0);
  });
});

// Mutating: uses CLM-2024-2092, which no other test depends on.
test.describe("recording a decision", () => {
  test("a person decides once, and it sticks", async ({ page }) => {
    const { keys } = e2e();
    await signIn(page, keys.ALICE);
    await page.goto("/claims/CLM-2024-2092");
    await page.getByPlaceholder("Note (optional)").fill("Missing police report; denying pending documents.");
    await page.getByRole("button", { name: "Deny" }).click();

    await expect(page.getByText("Decision recorded.")).toBeVisible();
    await expect(page.getByText("Missing police report; denying pending documents.", { exact: false })).toBeVisible();
    await expect(page.getByText("by alice", { exact: false })).toBeVisible(); // taken from the key, not typed
    await expect(page.getByText("The decision is final here.", { exact: false })).toBeVisible();
    await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0); // the form is gone

    await page.reload(); // survives a reload (it is in the API, not the page)
    await expect(page.getByText("by alice", { exact: false })).toBeVisible();

    await page.goto("/"); // and the queue reflects it
    await expect(page.getByRole("row", { name: /CLM-2024-2092/ }).getByText("Denied")).toBeVisible();
  });

  test("a second, different decision cannot overwrite the first", async ({ page, request }) => {
    const { keys } = e2e();
    // the first decision above already stands; try to reverse it straight at the API as the same person
    const r = await request.put("http://localhost:3210/api/v1/claims/CLM-2024-2092/decision", {
      headers: { Authorization: `Bearer ${keys.ALICE}` },
      data: { decision: "APPROVED" },
    });
    expect(r.status()).toBe(409);
    expect((await r.json()).code).toBe("DECISION_ALREADY_RECORDED");
    await signIn(page, keys.ALICE);
    await page.goto("/claims/CLM-2024-2092");
    await expect(page.getByText("Denied").first()).toBeVisible();
  });
});
