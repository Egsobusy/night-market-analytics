// One-off: recapture the 9 thesis UI screenshots at 1440x900 @2x (matches existing).
// Usage: node capture_ui.mjs   (frontend must be reachable at http://localhost:3000)
import { chromium } from 'playwright';

const OUT = '../SOICT_DATN_Application_ENG_Template/Figure';
const BASE = 'http://localhost:3000';

// sidebar label -> output filename (no ext)
const PAGES = [
  ['Live Feed',    'ui_live'],
  ['Heatmap',      'ui_heatmap'],
  ['Proof',        'ui_proof'],
  ['Demographics', 'ui_demographics'],
  ['BI Dashboard', 'ui_bi'],
  ['Reports',      'ui_reports'],
  ['Line Editor',  'ui_lineeditor'],
  ['Cameras',      'ui_cameras'],
  ['Settings',     'ui_settings'],
];

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const browser = await chromium.launch();
const ctx = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  deviceScaleFactor: 2,
});
const page = await ctx.newPage();

// load app, inject admin session, reload so the SPA picks it up
await page.goto(BASE, { waitUntil: 'networkidle' });
await page.evaluate(() => {
  sessionStorage.setItem('nm_session', JSON.stringify({
    username: 'admin', name: 'Admin', role: 'admin',
  }));
});
await page.reload({ waitUntil: 'networkidle' });
await sleep(1500);

for (const [label, file] of PAGES) {
  try {
    await page.getByRole('link', { name: label, exact: true }).first().click();
  } catch (e) {
    // fallback: text match
    await page.locator(`a:has-text("${label}")`).first().click();
  }
  await page.waitForLoadState('networkidle').catch(() => {});
  // wait for any "Loading..." placeholder to disappear (data pages fetch async)
  await page
    .waitForFunction(() => !/Loading\.\.\./.test(document.body.innerText), null, { timeout: 15000 })
    .catch(() => {});
  await sleep(4500); // let charts/canvas finish animating
  await page.screenshot({ path: `${OUT}/${file}.png` });
  console.log('captured', file);
}

await browser.close();
console.log('done');
