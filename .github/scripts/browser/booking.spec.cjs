const { test, expect } = require("@playwright/test");

test("booking confirmation and returning to the calendar", async ({ page }) => {
  await page.goto("http://127.0.0.1:8123/");
  const slots = page.getByRole("group", { name: "Доступное время" });
  await slots.getByRole("button").first().click();
  await page.getByLabel("Ваше имя").fill("Проверка наставника");
  await page.getByLabel("Электронная почта").fill("mentor-test@example.com");

  const created = page.waitForResponse((response) =>
    new URL(response.url()).pathname === "/api/v1/bookings" &&
    response.request().method() === "POST"
  );
  await page.getByRole("button", { name: "Забронировать", exact: true }).click();
  expect((await created).status()).toBe(201);
  await expect(page.getByRole("heading", { name: "Встреча забронирована" })).toBeVisible();
  await expect(page.getByText(/mentor-test@example\.com/)).toBeVisible();

  await page.getByRole("button", { name: "Забронировать ещё" }).click();
  await expect(page.getByRole("heading", { name: "Подтвердить встречу" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Забронировать", exact: true })).toBeDisabled();
});
