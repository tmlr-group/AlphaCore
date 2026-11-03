// Drive the installed evaluation UI against real Diana analysis workers.
// The saved input records are constructed fixtures; no solver or judge is used.
import { chromium, expect } from "@playwright/test";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";

const [url, output, mode = "create"] = process.argv.slice(2);
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(url || "") || !output)
  throw new Error(
    "Usage: node evaluation-live.mjs LOOPBACK_URL OUTPUT [create|reopen]",
  );
if (!["create", "reopen"].includes(mode)) throw new Error("Invalid mode");
const destination = resolve(output);
await mkdir(destination, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({
  viewport: { width: 1440, height: 1000 },
});
context.setDefaultTimeout(15000);
const page = await context.newPage();
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
const watchdog = setTimeout(() => browser.close(), 90000);
try {
  let jobId;
  if (mode === "create") {
    await page.goto(url);
    await expect(
      page.getByText("Evaluation Runs", { exact: true }),
    ).toBeVisible();
    await expect(page.getByText("fixture-run", { exact: true })).toBeVisible();
    await page.getByRole("checkbox").first().check();
    await page
      .getByRole("button", { name: "Analyze (1)", exact: true })
      .click();
    await expect(
      page.getByRole("heading", { name: "Analyze saved runs" }),
    ).toBeVisible();
    const response = page.waitForResponse(
      (r) =>
        r.url() === `${url}/api/analyses` && r.request().method() === "POST",
    );
    await page
      .getByRole("button", { name: "Start analysis", exact: true })
      .click();
    const submitted = await response;
    expect(submitted.status()).toBe(201);
    jobId = (await submitted.json()).job_id;
  } else {
    const prior = JSON.parse(
      await readFile(join(destination, "create.json"), "utf8"),
    );
    jobId = prior.job_id;
    await page.goto(`${url}/analysis?job=${jobId}`);
  }
  await expect(page.getByText("Analysis outputs", { exact: true })).toBeVisible(
    { timeout: 60000 },
  );
  const status = await (
    await page.request.get(`${url}/api/analyses/${jobId}`)
  ).json();
  expect(status.status).toBe("completed");
  const outputs = await (
    await page.request.get(`${url}/api/analyses/${jobId}/outputs`)
  ).json();
  expect(outputs.files.some((file) => file.name.endsWith(".png"))).toBeTruthy();
  expect(
    outputs.files.some((file) => file.name === "report.json"),
  ).toBeTruthy();
  const downloadEvent = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download all outputs (ZIP)" }).click();
  await (await downloadEvent).saveAs(join(destination, `${mode}.zip`));
  await page.screenshot({
    path: join(destination, `${mode}-desktop.png`),
    fullPage: true,
  });
  const narrowContext = await browser.newContext({
    viewport: { width: 390, height: 844 },
  });
  try {
    const narrowPage = await narrowContext.newPage();
    await narrowPage.goto(`${url}/analysis?job=${jobId}`);
    await expect(
      narrowPage.getByRole("heading", { name: "Analyze saved runs" }),
    ).toBeVisible();
    await expect(
      narrowPage.getByText("Analysis outputs", { exact: true }),
    ).toBeVisible();
    await narrowPage.screenshot({
      path: join(destination, `${mode}-narrow.png`),
      animations: "disabled",
    });
    const dimensions = await narrowPage.evaluate(() => ({
      viewport: window.innerWidth,
      content: document.documentElement.scrollWidth,
    }));
    await writeFile(
      join(destination, `${mode}-narrow-layout.json`),
      JSON.stringify(dimensions),
    );
  } finally {
    await narrowContext.close();
  }
  expect(errors).toEqual([]);
  await writeFile(
    join(destination, `${mode}.json`),
    JSON.stringify(
      {
        status: "passed",
        mode,
        browser: browser.version(),
        job_id: jobId,
        job: status,
        outputs,
        page_errors: errors,
      },
      null,
      2,
    ),
  );
} finally {
  clearTimeout(watchdog);
  await context.close();
  await browser.close();
}
