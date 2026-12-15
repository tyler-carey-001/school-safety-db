import { test, expect } from "@playwright/test";

// A school that is always in fixtures/sample.sql.
const SCHOOL_ID = "320048000201";
const SCHOOL_NAME = /AGNES RISLEY ELEMENTARY/i;

test("home page loads and offers search", async ({ page }) => {
  const res = await page.goto("/");
  expect(res.status()).toBe(200);
  await expect(page.getByRole("heading", { name: "Find a school" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Search by school, district or city" })).toBeVisible();
});

test("search for a school, open its report, see the map", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("textbox", { name: "Search by school, district or city" }).fill("Agnes Risley");
  // Search is debounced (no submit button); wait for the result link.
  const result = page.locator(`a[href="/schools/${SCHOOL_ID}"]`).first();
  await expect(result).toBeVisible();
  await result.click();

  await expect(page).toHaveURL(new RegExp(`/schools/${SCHOOL_ID}$`));
  await expect(page.getByText(SCHOOL_NAME).first()).toBeVisible();
  await expect(page.locator(".leaflet-container").first()).toBeVisible();
});

test("direct load serves the pre-rendered school page with its map", async ({ page }) => {
  const res = await page.goto(`/schools/${SCHOOL_ID}`);
  expect(res.status()).toBe(200);
  await expect(page).toHaveTitle(SCHOOL_NAME);
  // The static page embeds vanilla Leaflet into #school-map.
  await expect(page.locator("#school-map.leaflet-container")).toBeVisible();
});

test("unknown paths are real 404s, not the SPA shell", async ({ page }) => {
  const res = await page.goto("/zzz-e2e-not-a-page");
  expect(res.status()).toBe(404);
});
