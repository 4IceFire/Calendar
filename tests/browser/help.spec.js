const { test, expect } = require('@playwright/test');

test.beforeEach(async ({ page, request }) => {
  const health = await request.get('/__help_fixture__/health');
  expect((await health.json()).fixture).toBe('tdeck-help-ui');
  expect((await request.post('/__help_fixture__/reset')).ok()).toBeTruthy();
  await page.request.get('/__help_fixture__/login?uid=2');
});

test('submit-only Help confirms durable save and Admin safely triages', async ({ page }, testInfo) => {
  await page.goto('/help');
  await page.getByLabel('Request type').selectOption('feature');
  await page.getByLabel('Subject', { exact: true }).fill('<img src=x onerror=alert(1)> @everyone');
  await page.getByLabel('Description').fill('Please add a safer workflow. <script>alert(1)</script>');
  await page.getByRole('button', { name: 'Send request' }).click();
  await expect(page.getByRole('status')).toHaveText('Your request has been saved.');
  await expect(page.getByLabel('Subject', { exact: true })).toHaveValue('');
  await expect(page.locator('a[href*="requests"]')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('help-confirmation.png'), fullPage: true });
  await page.request.get('/__help_fixture__/login?uid=1');
  await page.goto('/admin/help-requests');
  await expect(page.locator('.help-request')).toHaveCount(1);
  await expect(page.locator('.help-request h2')).toHaveText('<img src=x onerror=alert(1)> @everyone');
  await expect(page.locator('.help-request img, .help-request script')).toHaveCount(0);
  await expect(page.locator('.help-request')).toContainText('operator');
  await expect(page.locator('.help-request')).toContainText('pending');
  await expect(page.locator('.help-request')).toContainText('Unconfigured campus');
  await expect(page.locator('.help-request')).toContainText('not_connected');
  await page.getByLabel('Status', { exact: true }).selectOption('in_progress');
  await expect(page.getByRole('status')).toHaveText('Saved.');
  await page.reload();
  await expect(page.getByLabel('Status', { exact: true })).toHaveValue('in_progress');
  await page.screenshot({ path: testInfo.outputPath('help-admin.png'), fullPage: true });
});

test('lost submit response retries same durable request and never clears early', async ({ page }) => {
  await page.goto('/help');
  await page.getByLabel('Subject', { exact: true }).fill('Retry fixture');
  await page.getByLabel('Description').fill('Only save once');
  let first = true;
  await page.route('**/api/help/requests', async route => {
    if (first) {
      first = false;
      await route.fetch(); // Real handler commits, but browser never receives acknowledgement.
      await route.abort();
    } else await route.continue();
  });
  await page.getByRole('button', { name: 'Send request' }).click();
  await expect(page.getByRole('status')).toContainText('not confirmed');
  await expect(page.getByLabel('Subject', { exact: true })).toHaveValue('Retry fixture');
  await page.getByRole('button', { name: 'Send request' }).click();
  await expect(page.getByRole('status')).toHaveText('Your request has been saved.');
  await page.request.get('/__help_fixture__/login?uid=1');
  expect((await (await page.request.get('/api/admin/help-requests')).json()).requests).toHaveLength(1);
});
