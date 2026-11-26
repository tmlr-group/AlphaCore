import { readFile } from "node:fs/promises";
import { test, expect } from "@playwright/test";

const origin = "http://127.0.0.1:49992";
const root = new URL(
  "../../src/alphacore_gui/evaluation/web/",
  import.meta.url,
);

const summary = (run_id) => ({
  run_id,
  agent: run_id,
  agent_version: "1",
  benchmark: "fixture",
  total_tasks: 0,
  completed: 0,
  failed: 0,
  accuracy: 0,
  accuracy_total: 0,
  mean_wall_time_sec: 0,
  total_tokens: {},
  per_category: {},
  error_distribution: {},
  num_samples: 1,
});

for (const comparison of [false, true]) {
  test(`late evaluation ${comparison ? "comparison" : "detail"} response cannot replace the current route`, async ({
    page,
    context,
  }) => {
    const routeFor = (name) =>
      comparison ? `/compare?runs=${name},other` : `/runs/${name}`;
    let release;
    const hold = new Promise((resolve) => {
      release = resolve;
    });
    await context.route("**/*", async (route) => {
      const url = new URL(route.request().url());
      if (url.origin !== origin) return route.abort();
      if (url.pathname.startsWith("/api/")) {
        if (url.pathname.endsWith("/workflow")) {
          return route.fulfill({
            status: 404,
            json: { detail: "No workflow fixture" },
          });
        }
        if (
          !url.pathname.startsWith(comparison ? "/api/compare" : "/api/runs/")
        ) {
          return route.fulfill({ json: { workspace: {}, operations: [] } });
        }
        const name = comparison
          ? url.searchParams.get("runs").split(",")[0]
          : url.pathname.split("/").at(-1);
        if (name === "earlier") await hold;
        const json = comparison
          ? [name, "other"].map((run_id) => ({
              run_id,
              summary: summary(run_id),
              results_by_task: {},
            }))
          : { summary: summary(name), config: null, results: [] };
        return route.fulfill({ json });
      }
      const script = url.pathname.startsWith("/assets/");
      return route.fulfill({
        body: await readFile(
          new URL(script ? url.pathname.slice(1) : "index.html", root),
        ),
        contentType: script ? "text/javascript" : "text/html",
      });
    });
    const request = page.waitForRequest((r) =>
      r.url().includes(`/api${routeFor("earlier")}`),
    );
    await page.goto(origin + routeFor("earlier"));
    await request;
    await page.evaluate((path) => {
      history.pushState({}, "", path);
      window.dispatchEvent(new PopStateEvent("popstate"));
    }, routeFor("current"));
    await expect(
      page.getByText("current", { exact: true }).first(),
    ).toBeVisible();
    const response = page.waitForResponse((r) =>
      r.url().includes(`/api${routeFor("earlier")}`),
    );
    release();
    await response;
    await page.evaluate(
      () =>
        new Promise((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(resolve)),
        ),
    );
    await expect(
      page.getByText("earlier", { exact: true }).first(),
    ).toHaveCount(0);
    await expect(
      page.getByText("current", { exact: true }).first(),
    ).toBeVisible();
  });
}
