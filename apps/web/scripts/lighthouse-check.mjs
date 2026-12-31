import { spawn } from "node:child_process";
import { chromium } from "@playwright/test";
import lighthouse, { desktopConfig } from "lighthouse";

const API_BASE = process.env.API_BASE_URL || "http://127.0.0.1:8080";
const WEB_URL = process.env.WEB_URL || "http://127.0.0.1:4173/";
const CDP_PORT = Number(process.env.LIGHTHOUSE_CDP_PORT || 9222);
const MIN_SCORE = 0.9;
const CATEGORIES = ["performance", "accessibility", "best-practices"];

async function registerSessionCookie() {
  const ts = Date.now();
  const res = await fetch(`${API_BASE}/v1/auth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      email: `lighthouse-${ts}@example.com`,
      password: "lighthouse-synthetic-password-1234",
      org_slug: `lh-org-${ts}`,
      org_name: `Lighthouse Org ${ts}`,
    }),
  });
  if (!res.ok) {
    throw new Error(`Lighthouse auth setup failed: ${res.status} ${await res.text()}`);
  }
  const setCookie = res.headers.getSetCookie?.() ?? [res.headers.get("set-cookie") ?? ""];
  for (const header of setCookie) {
    const match = header.match(/evalgate_session=([^;]+)/);
    if (match) {
      return `evalgate_session=${match[1]}`;
    }
  }
  throw new Error("Could not extract evalgate_session cookie from register response.");
}

async function waitForCdpReady(port, timeoutMs = 15_000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const resp = await fetch(`http://127.0.0.1:${port}/json/version`);
      if (resp.ok) {
        return;
      }
    } catch {
      // Chromium still starting
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`Chromium CDP endpoint on port ${port} did not become ready in time.`);
}

async function main() {
  const sessionCookie = await registerSessionCookie();
  const executablePath = chromium.executablePath();
  const browser = spawn(
    executablePath,
    [
      `--remote-debugging-port=${CDP_PORT}`,
      "--headless=new",
      "--no-sandbox",
      "--disable-dev-shm-usage",
      "--disable-gpu",
      "about:blank",
    ],
    { stdio: "ignore" },
  );

  try {
    await waitForCdpReady(CDP_PORT);
    const config = {
      ...desktopConfig,
      settings: {
        ...desktopConfig.settings,
        formFactor: "desktop",
        screenEmulation: { disabled: true },
        throttlingMethod: "provided",
        onlyCategories: CATEGORIES,
      },
    };
    const runnerResult = await lighthouse(
      WEB_URL,
      {
        port: CDP_PORT,
        output: "json",
        logLevel: "error",
        onlyCategories: CATEGORIES,
        extraHeaders: { Cookie: sessionCookie },
      },
      config,
    );
    if (!runnerResult?.lhr) {
      throw new Error("Lighthouse did not return a valid report.");
    }

    const { categories, audits } = runnerResult.lhr;
    const failures = [];
    for (const key of CATEGORIES) {
      const cat = categories[key];
      const score = cat?.score ?? 0;
      console.log(`Lighthouse ${key}: ${(score * 100).toFixed(0)} (min ${(MIN_SCORE * 100).toFixed(0)})`);
      if (score < MIN_SCORE) {
        const failedRefs = (cat?.auditRefs ?? [])
          .map((ref) => audits[ref.id])
          .filter((audit) => audit && audit.score !== null && audit.score < 1)
          .map((audit) => `${audit.id} (${audit.score})`)
          .slice(0, 8);
        failures.push(`${key}=${score.toFixed(2)} [${failedRefs.join(", ")}]`);
      }
    }
    if (failures.length > 0) {
      throw new Error(`Lighthouse threshold failed: ${failures.join("; ")}`);
    }
  } finally {
    browser.kill("SIGTERM");
  }
}

await main();
