"""Rendered calendar acceptance. Requires the marker-protected private fixture."""
import argparse
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--ready-file', required=True)
    parser.add_argument('--evidence', required=True)
    parser.add_argument('--project', default='all')
    args = parser.parse_args()
    base = json.loads(Path(args.ready_file).read_text())['url']
    assert base.startswith('http://127.0.0.1:')
    evidence = Path(args.evidence)
    results = []
    projects = [('chromium', 1440, 1000, False), ('firefox', 1920, 1080, False),
                ('webkit', 1440, 1000, False), ('chromium', 390, 844, True), ('webkit', 320, 740, True)]
    with sync_playwright() as p:
        for engine, width, height, mobile in projects:
            name = engine + ('-mobile' if mobile else '-desktop')
            if args.project != 'all' and args.project != name:
                continue
            executable = os.environ.get('TDECK_BROWSER_' + engine.upper())
            browser = getattr(p, engine).launch(**({'executable_path': executable} if executable else {}))
            context = browser.new_context(viewport={'width':width, 'height':height},
                is_mobile=mobile, has_touch=mobile, timezone_id='America/Los_Angeles')
            page = context.new_page()
            errors = []
            writes = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('request', lambda r: writes.append(r.url) if r.method in ('POST','PUT','DELETE','PATCH') and '/api/' in r.url else None)
            assert context.request.get(base + '/__calendar_fixture__/health').json()['isolated']
            assert context.request.post(base + '/__calendar_fixture__/reset').ok
            assert context.request.get(base + '/__calendar_fixture__/login').ok
            page.goto(base + '/calendar?month=2026-12&date=2026-12-06')
            expect(page.locator('#calendar-days')).to_be_visible()
            expect(page.locator('[data-date="2026-12-06"]')).to_be_visible()
            assert not writes, writes  # Navigation/preview must not execute anything.
            page.locator('[data-date="2026-12-06"]').click()
            page.get_by_role('link', name='Add event on this date').click()
            expect(page.locator('#event-form > .mb-3 input[name="name"]')).to_be_visible()
            expect(page.get_by_role('button', name='Create Event', exact=True)).to_be_enabled()
            expect(page.locator('input[name="date"]')).to_have_value('2026-12-06')
            page.locator('#event-form > .mb-3 input[name="name"]').fill('Sunday service')
            page.locator('input[name="time"]').fill('10:00')
            page.locator('select[name="repeating"]').select_option('true')
            expect(page.locator('select[name="day"]')).to_have_value('Sunday')
            page.locator('input[name="end_date"]').fill('2026-12-27')
            page.get_by_role('button', name='Add Trigger', exact=True).click()
            page.locator('.trigger-row input[name="buttonURL"]').fill('1/0/1')
            page.locator('.trigger-row select[name="typeOfTrigger"]').select_option('AT')
            page.get_by_role('button', name='Create Event', exact=True).click()
            page.wait_for_url('**/calendar?**')
            expect(page.locator('#date-agenda')).to_contain_text('Sunday service')
            saved = context.request.get(base + '/api/ui/events').json()
            assert len(saved) == 1 and saved[0]['end_date'] == '2026-12-27'
            uid = saved[0]['times'][0]['uid']
            page.locator('[data-date="2026-12-13"]').click()
            page.get_by_role('button', name='Skip this date', exact=True).click()
            expect(page.locator('#date-agenda')).to_contain_text('Skipped')
            page.reload()
            expect(page.locator('#date-agenda')).to_contain_text('Skipped')
            page.screenshot(path=str(evidence / (name + '-skipped.png')), full_page=True)
            page.get_by_role('button', name='Reinstate this date', exact=True).click()
            expect(page.get_by_role('button', name='Skip this date', exact=True)).to_be_visible()
            page.locator('[data-date="2026-12-20"]').click()
            page.get_by_role('link', name='Add event on this date').click()
            expect(page.get_by_role('button', name='Create Event', exact=True)).to_be_enabled()
            page.locator('#event-form > .mb-3 input[name="name"]').fill('Christmas special')
            page.locator('input[name="time"]').fill('10:00')
            page.get_by_role('button', name='Add Trigger', exact=True).click()
            page.locator('.trigger-row input[name="buttonURL"]').fill('1/0/2')
            page.locator('.trigger-row select[name="typeOfTrigger"]').select_option('AT')
            page.get_by_role('button', name='Create Event', exact=True).click()
            page.wait_for_url('**/calendar?**')
            expect(page.locator('#date-agenda')).to_contain_text('Same-time overlap')
            expect(page.locator('#date-agenda')).to_contain_text('Christmas special')
            expect(page.locator('#date-agenda')).to_contain_text('Sunday service')
            page.screenshot(path=str(evidence / (name + '-overlap.png')), full_page=True)
            page.evaluate("document.documentElement.setAttribute('data-bs-theme','dark')")
            page.screenshot(path=str(evidence / (name + '-dark.png')), full_page=True)
            page.evaluate("document.documentElement.setAttribute('data-bs-theme','light')")
            page.locator('#date-agenda').get_by_role('link', name='Edit series').click()
            expect(page.locator('input[name="end_date"]')).to_have_value('2026-12-27')
            expect(page.get_by_role('button', name='Save Changes')).to_be_enabled()
            page.locator('input[name="end_date"]').fill('2026-12-01')
            page.get_by_role('button', name='Save Changes').click()
            expect(page.locator('#event-feedback')).to_contain_text('Not saved')
            expect(page.locator('input[name="end_date"]')).to_have_value('2026-12-01')
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Editor page overflow'
            assert page.locator('.trigger-row input[name="buttonURL"]').bounding_box()['width'] >= 150, 'Companion target field is squeezed'
            page.screenshot(path=str(evidence / (name + '-validation.png')), full_page=True)
            assert context.request.get(base + '/api/ui/events').json()[0]['end_date'] == '2026-12-27'
            page.locator('input[name="end_date"]').fill('2026-12-27')
            page.locator('#event-form > .mb-3 input[name="name"]').fill('Sunday service edited')
            page.get_by_role('button', name='Save Changes').click()
            page.wait_for_url('**/calendar?**')
            persisted = context.request.get(base + '/api/ui/events').json()
            assert persisted[0]['id'] == saved[0]['id'] and persisted[0]['times'][0]['uid'] == uid
            assert persisted[0]['name'] == 'Sunday service edited'
            expect(page.locator('#calendar-days')).to_be_visible()
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Page overflow'
            page.get_by_role('button', name='Next month').click()
            expect(page.locator('#calendar-month')).to_have_text('January 2027')
            page.get_by_role('button', name='Previous month').click()
            expect(page.locator('#calendar-month')).to_have_text('December 2026')
            page.locator('[data-date="2026-12-13"]').click()
            def rejected(route):
                if route.request.method == 'PUT':
                    route.fulfill(status=503, content_type='application/json', body='{"error":"Synthetic save failure"}')
                else:
                    route.continue_()
            page.route('**/api/events/*', rejected)
            page.get_by_role('button', name='Skip this date', exact=True).click()
            expect(page.locator('#calendar-feedback')).to_contain_text('Not saved: Synthetic save failure')
            expect(page.get_by_role('button', name='Skip this date', exact=True)).to_be_enabled()
            assert context.request.get(base + '/api/ui/events').json()[0]['skipped_dates'] == []
            page.unroute('**/api/events/*', rejected)
            page.locator('summary').filter(has_text='All events and series').click()
            regular = page.locator('.calendar-series-item').filter(has_text='Sunday service edited')
            regular.get_by_role('button', name='Pause series / event').click()
            expect(page.locator('#date-agenda')).to_contain_text('Series paused')
            expect(regular.get_by_role('button', name='Enable series / event')).to_be_enabled()
            regular.get_by_role('button', name='Enable series / event').click()
            expect(page.locator('#date-agenda')).to_contain_text('Scheduled')
            page.once('dialog', lambda dialog: dialog.accept())
            page.locator('.calendar-series-item').filter(has_text='Christmas special').get_by_role('button', name='Delete', exact=True).click()
            expect(page.locator('#calendar-feedback')).to_have_text('Saved.')
            assert len(context.request.get(base + '/api/ui/events').json()) == 1
            page.route('**/api/events/*', lambda route: route.fulfill(status=503, content_type='application/json', body='{}'))
            page.goto(base + '/calendar/edit/' + str(saved[0]['id']))
            expect(page.locator('#event-feedback')).to_contain_text('Event not loaded')
            expect(page.get_by_role('button', name='Save Changes')).to_be_disabled()
            denied = browser.new_context()
            assert denied.request.get(base + '/__calendar_fixture__/login?uid=2').ok
            denied_page = denied.new_page()
            assert denied_page.goto(base + '/calendar').status == 403
            assert denied.request.get(base + '/api/ui/events?month=2026-12').status == 403
            denied.close()
            assert not errors, errors
            assert not any('/apply' in url or '/press' in url for url in writes), writes
            results.append({'project':name, 'status':'passed', 'width':width, 'browser_timezone':'America/Los_Angeles', 'writes':writes})
            (evidence / 'browser-results.json').write_text(json.dumps(results, indent=2))
            print(name + ': PASS', flush=True)
            browser.close()

if __name__ == '__main__':
    main()
