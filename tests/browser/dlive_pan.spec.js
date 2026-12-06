const {test, expect} = require('@playwright/test');
const {collectPageErrors, installCommonReadMocks} = require('./helpers');
const prefix = '/__dlive_fixture__/';
test.setTimeout(60000);
test.beforeEach(async ({page}) => {
  const health = await (await page.request.get(prefix + 'health')).json();
  expect(health.fixture).toBe('tdeck-dlive');
  expect(health.isolated).toBe(true);
  expect(health.config.dlive_pan_enabled).toBe(true);
  expect((await page.request.post(prefix + 'reset')).ok()).toBe(true);
  expect((await page.request.get(prefix + 'login')).ok()).toBe(true);
  await installCommonReadMocks(page);
});

test('observed stereo pan is independent of level availability and confirms actual F0 feedback', async ({page}, info) => {
  const errors = collectPageErrors(page);
  await page.goto('/personal-mixes');
  await page.getByRole('button', {name: 'IEM', exact: true}).click();
  const pan = page.locator('#digico-pan-1');
  await expect(pan).toBeEnabled({timeout: 15000});
  await expect(pan).toHaveValue('0.5');
  expect((await page.request.post(prefix + 'pan-feedback', {data: {value: 74}})).ok()).toBe(true);
  await expect(pan).toHaveValue('1');
  const post = page.waitForResponse(r => r.url().includes('/aux/2002/channel/1/pan') && r.request().method() === 'POST');
  await pan.press('Home');
  const response = await post;
  expect(response.ok()).toBe(true);
  expect((await response.json()).confirmed).toBe(true);
  await expect(pan).toHaveValue('0');
  const health = await (await page.request.get(prefix + 'health')).json();
  expect(health.pan_writes.some(m => m.startsWith('f00001002e') && m.endsWith('1b9000020000f7'))).toBe(true);
  expect((await page.request.post(prefix + 'pan-feedback', {data: {value: 0, ambiguous: true}})).ok()).toBe(true);
  await expect(pan).toBeDisabled({timeout: 15000});
  await expect(page.locator('#digico-level-1')).toBeEnabled();
  await expect(page.locator('.digico-pan-readiness').first()).toContainText('ambiguous');
  await page.screenshot({path: info.outputPath('stereo-pan-guard.png'), fullPage: true});
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  expect(errors).toEqual([]);
});

test('pending pan is distinct, ignored writes persist as errors, stalled reads disable pan locally', async ({page}) => {
  await page.goto('/personal-mixes');
  await page.getByRole('button', {name: 'IEM', exact: true}).click();
  const pan = page.locator('#digico-pan-1');
  await expect(pan).toBeEnabled({timeout: 15000});
  expect((await page.request.post(prefix + 'pan-feedback', {data: {value: 37, accept: false}})).ok()).toBe(true);
  let release;
  const held = new Promise(resolve => { release = resolve; });
  let reached;
  const arrived = new Promise(resolve => { reached = resolve; });
  await page.route('**/aux/2002/channel/1/pan', async route => {
    reached();
    await held;
    await route.continue();
  });
  const response = page.waitForResponse(r => r.url().includes('/aux/2002/channel/1/pan') && r.request().method() === 'POST');
  await pan.press('Home');
  await arrived;
  let pendingDisabled, pendingText;
  try {
    pendingDisabled = await pan.isDisabled();
    pendingText = await page.locator('.digico-pan-control .digico-value').first().textContent();
  } finally { release(); }
  expect((await response).status()).toBe(503);
  expect(pendingDisabled).toBe(true);
  expect(pendingText).toContain('Pending');
  await expect(page.locator('.digico-pan-readiness').first()).toContainText('unconfirmed');
  await expect(pan).toHaveValue('0.5');
  expect((await (await page.request.get(prefix + 'health')).json()).pan_writes).toHaveLength(1);
  await page.route('**/aux/2002/state*', route => route.abort());
  await expect(pan).toBeDisabled({timeout: 3000});
});

test('admin setup preserves explicit commissioned slot and opt-in on normal saves', async ({page}) => {
  expect((await page.request.get(prefix + 'login?admin=1')).ok()).toBe(true);
  await page.goto('/config/digico');
  await expect(page.locator('#dlive-pan-enabled')).toBeChecked();
  await page.locator('[data-bs-target="#digico-tab-auxes"]').click();
  const slot = page.locator('#dlive-aux-mappings [data-key="pan_bus_slot"]').first();
  await expect(slot).toHaveValue('32');
  await page.locator('#dlive-aux-mappings [data-key="label"]').first().fill('Commissioned IEM');
  const save = page.waitForResponse(r => r.url().endsWith('/api/digico/setup') && r.request().method() === 'POST');
  await page.locator('#digico-setup-save').click();
  expect((await save).ok()).toBe(true);
  await page.reload();
  await page.locator('[data-bs-target="#digico-tab-auxes"]').click();
  await expect(slot).toHaveValue('32');
  const health = await (await page.request.get(prefix + 'health')).json();
  expect(health.config.dlive_pan_enabled).toBe(true);
  expect(health.pan_writes).toEqual([]);
});
