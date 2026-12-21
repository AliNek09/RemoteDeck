import { expect, test } from "@playwright/test";

for (const approved of [true, false]) {
  test(
    approved ? "Approve an operation" : "Decline an operation",
    async ({ page }) => {
      const errors: string[] = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await page.goto("/#token=browser-test-token");
      await page.getByLabel("Message").fill("Review test operation");
      await page.getByRole("button", { name: "Send ↑" }).click();
      await expect(
        page.getByRole("heading", { name: "Review requested change" }),
      ).toBeVisible();
      await expect(page.getByText("FPS — 40", { exact: true })).toBeVisible();
      await page
        .getByRole("button", {
          name: approved ? "Approve" : "Decline",
          exact: true,
        })
        .click();
      await expect(
        page.getByText(
          approved ? "Operation completed." : "Operation declined.",
          { exact: true },
        ),
      ).toBeVisible();
      expect(errors).toEqual([]);
    },
  );
}

test("Switch between Russian and English", async ({ page }) => {
  await page.goto("/#token=browser-test-token");
  await page.getByLabel("Language").selectOption("ru");
  await expect(
    page.getByRole("heading", { name: "Управление Steam Deck" }),
  ).toBeVisible();
  await expect(page.getByLabel("Сообщение")).toBeVisible();
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Управление Steam Deck" }),
  ).toBeVisible();
  await page.getByLabel("Язык").selectOption("en");
  await expect(
    page.getByRole("heading", { name: "Deck workspace" }),
  ).toBeVisible();
});

test("Select model and reasoning effort", async ({ page }) => {
  await page.goto("/#token=browser-test-token");
  await page.getByLabel("Model", { exact: true }).selectOption("test-model");
  await page.getByLabel("Reasoning", { exact: true }).selectOption("high");
  await page.getByLabel("Message").fill("Use selected options");
  await page.getByRole("button", { name: "Send ↑" }).click();
  await expect(
    page.getByRole("heading", { name: "Review requested change" }),
  ).toBeVisible();
  await expect(page.getByText(/Model test-model, effort high/)).toBeVisible();
  await page.getByRole("button", { name: "Decline", exact: true }).click();
});
