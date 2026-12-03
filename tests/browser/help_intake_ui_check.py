"""Actual browser checks against the isolated, authenticated Help fixture."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--python', required=True)
    parser.add_argument('--chromium', required=True)
    parser.add_argument('--evidence', required=True)
    args = parser.parse_args()
    evidence = Path(args.evidence).resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    checks = []
    with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as private:
        ready = Path(private) / 'ready.json'
        with (evidence / 'fixture.log').open('w') as log:
            process = subprocess.Popen([args.python, str(ROOT / 'tests/help_intake_browser_fixture.py'), '--ready-file', str(ready)],
                                       cwd=private, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'), stdout=log, stderr=subprocess.STDOUT)
            try:
                deadline = time.monotonic() + 45
                while not ready.exists() and time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError('Fixture exited; inspect fixture.log')
                    time.sleep(.1)
                settings = json.loads(ready.read_text())
                assert settings['fixture'] == 'tdeck-help-intake-ui-synthetic-v1'
                url = settings['url']
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=args.chromium, headless=True, args=['--no-sandbox'])
                    try:
                        context = browser.new_context(viewport={'width': 1440, 'height': 1000})
                        context.route('**/*', lambda route: route.continue_() if route.request.url.startswith(url + '/') else route.abort())
                        context.add_cookies([{'name': 'session', 'value': settings['cookies']['admin'], 'url': url}])
                        page = context.new_page()
                        errors = []
                        page.on('pageerror', lambda error: errors.append(str(error)))
                        page.goto(url + '/admin/help-requests')
                        expect(page.locator('.help-request')).to_have_count(2)
                        expect(page.locator('#help-intake-alert-badge')).to_have_text('1')
                        expect(page.locator('#help-intake-alert-badge')).to_be_visible()
                        assert page.locator('#help-requests img').count() == 0
                        checks.append('default Active excludes resolved; literal request markup; grey new count')
                        # Another real browser tab retains an old revision.
                        stale = context.new_page()
                        stale.goto(url + '/admin/help-requests')
                        expect(stale.locator('.help-request')).to_have_count(2)
                        request_id = settings['ids'][0]
                        selector = '.help-request[data-request-id="' + request_id + '"]'
                        page.locator(selector + ' select').select_option('resolved')
                        expect(page.locator(selector)).to_have_count(0)
                        expect(page.locator('#help-resolved-count')).to_have_text('2')
                        expect(page.locator('#help-intake-alert-badge')).to_be_hidden()
                        stale.locator(selector + ' select').select_option('in_progress')
                        expect(stale.locator(selector + ' .help-request-save-result')).to_contain_text('Request changed')
                        expect(stale.locator(selector + ' select')).to_have_value('new')
                        checks.append('resolve files request immediately; badge clears; stale tab save rejected')
                        stale.close()
                        page.locator('#help-resolved').click()
                        expect(page.locator('.help-request')).to_have_count(2)
                        page.locator(selector + ' select').select_option('new')
                        expect(page.locator(selector)).to_have_count(0)
                        expect(page.locator('#help-intake-alert-badge')).to_be_visible()
                        expect(page.locator('#help-intake-alert-badge')).to_have_text('1')
                        page.locator('#help-active').click()
                        expect(page.locator(selector)).to_have_count(1)
                        page.reload()
                        expect(page.locator(selector)).to_have_count(1)
                        checks.append('resolved request reopens without data loss and survives reload')
                        for width, height, theme in [(1920, 1080, 'light'), (1440, 900, 'dark'), (390, 844, 'light'), (320, 740, 'dark')]:
                            page.set_viewport_size({'width': width, 'height': height})
                            page.evaluate('(theme) => document.documentElement.setAttribute("data-bs-theme", theme)', theme)
                            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), f'Horizontal overflow at {width}'
                            controls = page.locator(selector + ' select').bounding_box()
                            assert controls and controls['width'] >= 100
                            notification = page.locator('#help-intake-alert-badge').bounding_box()
                            assert notification and notification['y'] >= 0, 'Help badge clipped above viewport'
                            page.screenshot(path=str(evidence / f'intake-{width}-{theme}.png'), full_page=True)
                        checks.append('rendered desktop/mobile 1920/1440/390/320, light/dark, no horizontal overflow')
                        # Both real badge components must have distinct, nonoverlapping boxes.
                        page.evaluate("() => {const el=document.getElementById('activity-log-alert-badge');el.classList.remove('d-none');el.classList.add('tdeck-log-alert-warning');el.textContent='3';}")
                        a = page.locator('#activity-log-alert-badge').bounding_box()
                        b = page.locator('#help-intake-alert-badge').bounding_box()
                        assert a and b and (a['x'] + a['width'] <= b['x'] or b['x'] + b['width'] <= a['x'])
                        checks.append('simultaneously visible log and grey Help badges do not overlap')
                        requester = browser.new_context()
                        requester.add_cookies([{'name': 'session', 'value': settings['cookies']['operator'], 'url': url}])
                        form = requester.new_page()
                        form.goto(url + '/help')
                        form.locator('#help-subject').fill('New request while intake is open')
                        form.locator('#help-description').fill('Synthetic request submitted through the real user form; no sender is running.')
                        form.locator('#help-form button[type=submit]').click()
                        expect(form.locator('#help-result')).to_contain_text('saved')
                        expect(page.locator('#help-intake-alert-badge')).to_have_text('2', timeout=20000)
                        requester.close()
                        checks.append('real ordinary-user submission updates the admin badge through its normal polling')
                        # Temporary read failure hides the stale new-request count.
                        page.route('**/api/admin/help-requests/summary', lambda route: route.fulfill(status=503, content_type='application/json', body='{"ok":false}'))
                        page.evaluate("window.dispatchEvent(new Event('tdeck:help-updated'))")
                        expect(page.locator('#help-intake-alert-badge')).to_be_hidden()
                        page.unroute('**/api/admin/help-requests/summary')
                        checks.append('failed summary read does not retain a misleading count')
                        assert not errors, errors
                        context.close()
                        for role in ['operator', 'page_admin_only']:
                            other = browser.new_context(viewport={'width': 390, 'height': 844})
                            requests = []
                            other.add_cookies([{'name': 'session', 'value': settings['cookies'][role], 'url': url}])
                            tab = other.new_page()
                            tab.on('request', lambda request: requests.append(request.url))
                            tab.goto(url + '/help')
                            expect(tab.locator('#help-form')).to_be_visible()
                            assert tab.locator('#help-intake-alert-badge').count() == 0
                            assert not any('/help-requests/summary' in item for item in requests)
                            assert other.request.get(url + '/api/admin/help-requests/summary').status == 403
                            other.close()
                        checks.append('non-admin and page-admin-only browsers receive no badge/poll; direct summary denied')
                    finally:
                        browser.close()
                (evidence / 'browser-receipt.json').write_text(json.dumps({'passed': True, 'fixture_only': True, 'checks': checks}, indent=2))
                print(json.dumps({'passed': True, 'checks': checks}, indent=2))
            finally:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


if __name__ == '__main__':
    main()
