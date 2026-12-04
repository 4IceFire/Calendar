/* Installation-local civil dates: never parse event dates as browser-local instants. */
function _initScheduleCalendar(){
  const root = document.getElementById('schedule-calendar');
  if(!root) return;
  const params = new URLSearchParams(location.search);
  const validDate = value => /^\d{4}-\d{2}-\d{2}$/.test(value || '');
  let today = root.dataset.today;
  let selected = validDate(params.get('date')) ? params.get('date') : today;
  let month = /^\d{4}-\d{2}$/.test(params.get('month') || '') ? params.get('month') : selected.slice(0,7);
  if(selected.slice(0,7) !== month) selected = month + '-01';
  let occurrences = [], series = [], sequence = 0, busy = false;
  const days = document.getElementById('calendar-days');
  const agenda = document.getElementById('date-agenda');
  const feedback = document.getElementById('calendar-feedback');
  function node(tag, text, cls){
    const element = document.createElement(tag);
    if(text !== undefined) element.textContent = text;
    if(cls) element.className = cls;
    return element;
  }
  function civil(value){
    const parts = value.split('-').map(Number);
    return new Date(Date.UTC(parts[0], parts[1]-1, parts[2] || 1));
  }
  function label(value, options){ return civil(value).toLocaleDateString(undefined, Object.assign({timeZone:'UTC'}, options)); }
  function remember(){ history.replaceState(null, '', '/calendar?month=' + month + '&date=' + selected); }
  function editLink(event){
    const link = node('a', event.repeating ? 'Edit series' : 'Edit event', 'btn btn-outline-primary');
    link.href = '/calendar/edit/' + encodeURIComponent(event.id) + '?date=' + selected;
    return link;
  }
  async function mutate(id, body, method){
    if(busy) return;
    busy = true;
    let accepted = false, rejected = false;
    feedback.textContent = 'Saving…';
    root.querySelectorAll('button').forEach(button => { button.disabled = true; });
    try{
      const response = await fetch('/api/events/' + encodeURIComponent(id), {
        method:method || 'PUT', headers:{'Content-Type':'application/json'}, body:body ? JSON.stringify(body) : undefined
      });
      const data = await response.json();
      if(!response.ok){ rejected = true; throw new Error(data.error || 'Unable to save'); }
      accepted = true;
      await load();
      feedback.textContent = 'Saved.';
    }catch(error){
      feedback.textContent = accepted ? 'Saved, but schedule refresh failed. Refresh to confirm.'
        : (rejected ? 'Not saved: ' + error.message : 'Save not confirmed. Refresh before retrying.');
    }
    busy = false;
    root.querySelectorAll('button').forEach(button => { button.disabled = false; });
  }
  function renderAgenda(){
    agenda.innerHTML = '';
    document.getElementById('agenda-heading').textContent = label(selected, {weekday:'long',day:'numeric',month:'long',year:'numeric'});
    document.getElementById('add-event').href = '/calendar/new?date=' + selected;
    const items = occurrences.filter(item => item.date === selected);
    if(!items.length) agenda.appendChild(node('p', 'No events on this date.', 'text-muted'));
    items.forEach(item => {
      const article = node('article', undefined, 'calendar-agenda-item' + (item.skipped ? ' calendar-skipped' : ''));
      article.appendChild(node('h3', item.time.slice(0,5) + ' · ' + item.name));
      article.appendChild(node('div', (item.repeating ? 'Weekly series' : 'One-off special event') + ' · ' + item.trigger_count + ' triggers', 'text-muted'));
      article.appendChild(node('div', item.skipped ? 'Skipped — no triggers for this occurrence' : (!item.active ? 'Series paused — no triggers' : 'Scheduled'), 'calendar-status'));
      if(item.overlap) article.appendChild(node('p', 'Same-time overlap — both events remain scheduled.', 'calendar-overlap mb-0'));
      const actions = node('div', undefined, 'calendar-item-actions');
      actions.appendChild(editLink(item));
      if(selected >= today){
        const toggle = node('button', item.skipped ? 'Reinstate this date' : 'Skip this date', 'btn btn-outline-secondary');
        toggle.type = 'button';
        toggle.addEventListener('click', () => mutate(item.id, {occurrence:{date:selected,skipped:!item.skipped}}));
        actions.appendChild(toggle);
      }
      article.appendChild(actions);
      agenda.appendChild(article);
    });
  }
  function render(){
    remember();
    document.getElementById('calendar-month').textContent = label(month + '-01', {month:'long',year:'numeric'});
    days.innerHTML = '';
    const first = civil(month + '-01');
    for(let index=0; index<(first.getUTCDay()+6)%7; index++) days.appendChild(node('span'));
    const last = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth()+1,0)).getUTCDate();
    for(let number=1; number<=last; number++){
      const date = month + '-' + String(number).padStart(2,'0');
      const items = occurrences.filter(item => item.date === date);
      const button = node('button', undefined, 'calendar-day' + (date === today ? ' is-today' : ''));
      button.type = 'button'; button.dataset.date = date;
      button.setAttribute('aria-pressed', String(date === selected));
      button.setAttribute('aria-label', label(date, {day:'numeric',month:'long',year:'numeric'}) + ', ' + items.length + ' events');
      button.appendChild(node('span', String(number), 'calendar-number'));
      if(items.length){
        const count = node('span', String(items.length), 'calendar-count');
        count.appendChild(node('span', items.length === 1 ? ' event' : ' events', 'calendar-count-word'));
        button.appendChild(count);
      }
      items.slice(0,2).forEach(item => button.appendChild(node('span', (item.skipped ? 'Skipped · ' : (!item.active ? 'Paused · ' : '')) + item.time.slice(0,5) + ' ' + item.name, 'calendar-event-preview')));
      button.addEventListener('click', () => {
        if(busy) return;
        selected = date; feedback.textContent = ''; render();
        const current = days.querySelector('[data-date="' + date + '"]');
        if(current) current.focus();
      });
      days.appendChild(button);
    }
    renderAgenda();
    const list = document.getElementById('calendar-series');
    list.innerHTML = '';
    if(!series.length) list.appendChild(node('p', 'No saved events.'));
    series.forEach(item => {
      const row = node('div', undefined, 'calendar-series-item');
      row.appendChild(node('div', item.name + ' · ' + (item.repeating ? 'Weekly ' + item.day + ' from ' : 'One-off ') + item.date + (item.end_date ? ' through ' + item.end_date : '') + ' · ' + item.time.slice(0,5) + (!item.active ? ' · Paused' : '')));
      const actions = node('div', undefined, 'calendar-item-actions');
      actions.appendChild(editLink(item));
      const active = node('button', item.active ? 'Pause series / event' : 'Enable series / event', 'btn btn-outline-secondary');
      active.addEventListener('click', () => mutate(item.id, {active:!item.active}));
      const remove = node('button', 'Delete', 'btn btn-outline-danger');
      remove.addEventListener('click', () => { if(confirm('Delete "' + item.name + '" and all its occurrences? This cannot be undone.')) mutate(item.id, null, 'DELETE'); });
      actions.appendChild(active); actions.appendChild(remove); row.appendChild(actions); list.appendChild(row);
    });
  }
  async function load(){
    const own = ++sequence;
    agenda.textContent = 'Loading…'; days.innerHTML = '';
    try{
      const responses = await Promise.all([fetch('/api/ui/events?month=' + month, {cache:'no-store'}), fetch('/api/ui/events', {cache:'no-store'})]);
      if(responses.some(response => !response.ok)) throw new Error('Unable to read schedule');
      const data = await responses[0].json(), all = await responses[1].json();
      if(own !== sequence) return;
      if(!Array.isArray(data.occurrences) || !Array.isArray(all)) throw new Error('Invalid schedule response');
      today = data.today;
      document.getElementById('calendar-timezone').textContent = data.timezone;
      occurrences = data.occurrences; series = all; render();
    }catch(error){
      if(own !== sequence) return;
      agenda.textContent = 'Schedule unavailable. Refresh to retry.';
      document.getElementById('calendar-series').textContent = '';
      feedback.textContent = error.message;
      throw error;
    }
  }
  function moveMonth(offset){
    if(busy) return;
    const date = civil(month + '-01'); date.setUTCMonth(date.getUTCMonth()+offset);
    month = date.toISOString().slice(0,7); selected = month + '-01';
    feedback.textContent = ''; load().catch(() => {});
  }
  document.getElementById('calendar-prev').addEventListener('click', () => moveMonth(-1));
  document.getElementById('calendar-next').addEventListener('click', () => moveMonth(1));
  document.getElementById('calendar-today').addEventListener('click', () => { selected = today; month = today.slice(0,7); load().catch(() => {}); });
  document.getElementById('refresh-events').addEventListener('click', () => { feedback.textContent = ''; load().catch(() => {}); });
  load().catch(() => {});
}
_initScheduleCalendar();
