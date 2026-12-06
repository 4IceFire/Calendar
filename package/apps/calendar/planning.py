"""Read-only installation-local calendar projection and bounded event date validation."""
import calendar
from datetime import date, datetime, timedelta


def parse_date(value):
    if not isinstance(value, str):
        raise ValueError('Use a date in YYYY-MM-DD format')
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError('Use a date in YYYY-MM-DD format')
    return parsed


def validate_event_body(body, *, create=False):
    if not isinstance(body, dict):
        raise ValueError('Event must be an object')
    if create or 'name' in body:
        if not isinstance(body.get('name'), str) or not body['name'].strip():
            raise ValueError('Enter an event name')
    for key in ('active', 'repeating'):
        if key in body and type(body[key]) is not bool:
            raise ValueError(key + ' must be true or false')
    if 'times' in body:
        if not isinstance(body['times'], list) or any(not isinstance(item, dict) for item in body['times']):
            raise ValueError('Triggers must be a list of objects')
        for item in body['times']:
            if 'enabled' in item and type(item['enabled']) is not bool:
                raise ValueError('Trigger enabled must be true or false')


def date_options(body, start, previous_end=None):
    if not isinstance(body, dict):
        raise ValueError('Event must be an object')
    if 'skipped_dates' in body:
        raise ValueError('Use the selected occurrence control to skip or reinstate dates')
    end = previous_end
    if 'end_date' in body:
        value = body['end_date']
        end = None if value is None or value == '' else parse_date(value)
    if end is not None and end < start:
        raise ValueError('End date must be on or after the start date')
    return end


def change_occurrence(event, value):
    if not isinstance(value, dict) or set(value) != {'date', 'skipped'} or type(value['skipped']) is not bool:
        raise ValueError('Occurrence requires date and a true/false skipped value')
    selected = parse_date(value['date'])
    if selected < date.today():
        raise ValueError('Only today or future occurrences can be changed')
    if not event.occurs_on(selected, include_skipped=True):
        raise ValueError('This date is not an occurrence of the event')
    dates = set(event.skipped_dates)
    if value['skipped']:
        dates.add(selected)
    else:
        dates.discard(selected)
    event.skipped_dates = sorted(dates)


def month_preview(events, month):
    first = parse_date(month + '-01')
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    occurrences = []
    day = first
    while day <= last:
        for event in events:
            if event.occurs_on(day, include_skipped=True):
                occurrences.append({'id': event.id, 'name': event.name, 'date': day.isoformat(),
                    'time': event.time.isoformat(), 'repeating': event.repeating, 'active': event.active,
                    'skipped': day in event.skipped_dates, 'overlap': False,
                    'trigger_count': len(event.times)})
        if day == last:
            break
        day += timedelta(days=1)
    occurrences.sort(key=lambda item: (item['date'], item['time'], item['id']))
    counts = {}
    for item in occurrences:
        if item['active'] and not item['skipped']:
            key = (item['date'], item['time'])
            counts[key] = counts.get(key, 0) + 1
    for item in occurrences:
        item['overlap'] = bool(item['active'] and not item['skipped'] and counts.get((item['date'], item['time']), 0) > 1)
    # The scheduler uses server-local wall time. Do not reinterpret these dates in the browser timezone.
    local = datetime.now().astimezone()
    return {'month': month, 'today': local.date().isoformat(), 'timezone': str(local.tzinfo),
            'occurrences': occurrences}
