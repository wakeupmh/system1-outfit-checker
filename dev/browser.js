// Shared Playwright setup and helpers for dev/e2e.js and dev/rehearse.js.
const { chromium } = require("playwright");
const os = require("os");
const path = require("path");

const REPO = process.env.REPO || path.resolve(__dirname, "..");
const BASE = process.env.BASE || "http://localhost:9000";
const OUT = process.env.OUT || os.tmpdir();
const STOCK = ["deepfashion_0.jpg", "deepfashion_10.jpg", "deepfashion_4.jpg"]
  .map((f) => path.join(REPO, "bench", ".images", f));

function launchBrowser() {
  return chromium.launch({
    args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"],
  });
}

async function decided(page, timeout = 60000) {
  await page.waitForSelector('#mode-look:is([data-phase="revealed"], [data-phase="failed"])', { timeout });
  if (await page.$('#mode-look[data-phase="failed"]')) {
    throw new Error(`/choose failed: ${await page.textContent("#hint")}`);
  }
}

module.exports = { REPO, BASE, OUT, STOCK, launchBrowser, decided };
