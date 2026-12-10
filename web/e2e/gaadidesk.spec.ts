import { expect, test } from "@playwright/test";

test("both routes render across laptop and mobile viewports", async ({ page }, result) => {
  for (const [width, height] of [[1366, 768], [1280, 720], [1440, 900], [390, 844]]) {
    await page.setViewportSize({ width, height });
    for (const [route, title] of [["/", "landing"], ["/app", "desk"]]) {
      await page.goto(route);
      if (route === "/") {
        await expect(page.getByRole("heading", { level: 1, name: /Every service.*next step/ })).toBeVisible();
        await expect(page.locator("mark").filter({ hasText: "मंगलवार सुबह" })).toBeVisible();
      } else {
        await expect(page.getByRole("navigation", { name: "Customer queue" })).toBeVisible();
        await expect(page.getByText("Opening desk…")).toHaveCount(0);
        if (width < 900) await page.getByRole("button", { name: "Next steps", exact: true }).click();
        const nextStep = page.getByRole("complementary", { name: "Advisor actions" }).getByText("Next step", { exact: true });
        await expect(nextStep).toBeVisible();
        await expect(nextStep).toBeInViewport();
        if (width < 900) await page.getByRole("button", { name: "Queue", exact: true }).click();
      }
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow).toBeLessThanOrEqual(1);
      await page.screenshot({ path: result.outputPath(`gaadidesk-${title}-${width}x${height}.png`),
        fullPage: route === "/", animations: "disabled" });
    }
  }
});

test("advisor workflow persists drafts, handover, sales and supports evidence navigation", async ({ page }) => {
  await page.goto("/app");
  await expect(page.getByText("Demo session", { exact: true })).toBeVisible();
  const queue = page.getByRole("navigation", { name: "Customer queue" });
  await queue.getByRole("button", { name: /Bookings/ }).click();
  await page.getByRole("textbox", { name: "Search conversations" }).fill("Baleno");
  const row = queue.getByRole("button", { name: /Asha Patil/ });
  await row.focus();
  await expect(row).toBeFocused();
  await row.press("Enter");
  await expect(page.getByRole("heading", { name: "Asha Patil" })).toBeVisible();
  await page.getByRole("button", { name: "Show customer words" }).click();
  await expect(page.locator(".quote.highlighted")).toContainText("मंगलवार सुबह");
  await page.getByRole("button", { name: /Show evidence for मंगलवार सुबह/ }).click();
  await expect(page.locator("#evidence-result")).toContainText("Customer words");

  const draft = page.getByRole("textbox", { name: "Reply draft" });
  await draft.fill("Tuesday morning confirmed. Synthetic review.");
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("Draft saved.", { exact: true }).first()).toBeVisible();
  await page.getByLabel("Assign to").selectOption("Asha Rao");
  await expect(page.getByText("Workspace updated.", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: "Add handover note" }).click();
  await page.getByRole("textbox", { name: "Handover note" }).fill("Confirm the checklist with the workshop manager.");
  await page.getByRole("button", { name: "Save handover in demo" }).click();
  await expect(page.getByText("Handed over in demo", { exact: true })).toBeVisible();
  const [download] = await Promise.all([
    page.waitForEvent("download"), page.getByRole("button", { name: "Export summary" }).click(),
  ]);
  expect(download.suggestedFilename()).toBe("gaadidesk-handover.txt");

  await page.reload();
  await expect(page.getByText("Demo session", { exact: true })).toBeVisible();
  await queue.getByRole("button", { name: /Asha Patil/ }).click();
  await expect(draft).toHaveValue("Tuesday morning confirmed. Synthetic review.");
  await expect(page.getByText("Confirm the checklist with the workshop manager.", { exact: true })).toBeVisible();
  await queue.getByRole("button", { name: /^Sales/ }).click();
  await queue.getByRole("button", { name: /Meera Rao/ }).click();
  await page.getByLabel("Follow-up status").selectOption("queued");
  await expect(page.getByLabel("Follow-up status")).toHaveValue("queued");

  await page.getByRole("button", { name: "New example" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Scenario").selectOption("safeguard");
  await dialog.getByRole("button", { name: "Add saved example" }).click();
  await expect(page.getByRole("heading", { name: "Kavya Joshi" })).toBeVisible();
  await page.getByRole("button", { name: "Reset demo" }).click();
  await page.getByRole("button", { name: "Reset this session" }).click();
  await expect(queue.getByLabel("5 conversations")).toBeVisible();
});

test("saved examples, live-unavailable messaging and the local draft fallback work", async ({ page }) => {
  await page.route("**/api/workspace/**", (route) => route.fulfill({
    status: 503,
    json: { code: "RETRY_LATER", message: "Live demo temporarily unavailable." },
  }));
  await page.goto("/");
  const simulator = page.getByRole("region", { name: "Follow the conversation to the decision." });
  await simulator.getByRole("button", { name: "Change of time" }).click();
  await expect(simulator.getByRole("heading", { name: "Ask for another time" })).toBeVisible();
  await simulator.getByRole("button", { name: "Run live demo" }).click();
  await expect(simulator.getByText("Live demo temporarily unavailable.")).toBeVisible();
  await expect(simulator.getByText("Saved example", { exact: true })).toBeVisible();
  await page.goto("/app");
  await expect(page.getByText("Saved examples", { exact: true }).first()).toBeVisible();
  await page.getByRole("navigation", { name: "Customer queue" }).getByRole("button", { name: /Asha Patil/ }).click();
  await page.getByRole("textbox", { name: "Reply draft" }).fill("Offline synthetic draft.");
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("Draft saved.", { exact: true }).first()).toBeVisible();
  await page.reload();
  await page.getByRole("navigation", { name: "Customer queue" }).getByRole("button", { name: /Asha Patil/ }).click();
  await expect(page.getByRole("textbox", { name: "Reply draft" })).toHaveValue("Offline synthetic draft.");
});
