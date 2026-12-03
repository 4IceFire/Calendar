(function () {
  'use strict';
  var root = document.getElementById('help-requests');
  if (!root) return;
  var result = document.getElementById('help-admin-result');
  var older = document.getElementById('help-older');
  var newer = document.getElementById('help-newer');
  var view = 'active', offset = 0, generation = 0;
  var states = [['new', 'New'], ['in_progress', 'In progress'], ['resolved', 'Resolved']];
  function text(parent, tag, value, className) {
    var node = document.createElement(tag); node.textContent = value;
    if (className) node.className = className;
    parent.appendChild(node); return node;
  }
  function choose(next) {
    view = next; offset = 0;
    ['active', 'resolved'].forEach(function (name) {
      var button = document.getElementById('help-' + name);
      button.classList.toggle('btn-secondary', name === view);
      button.classList.toggle('btn-outline-secondary', name !== view);
      button.setAttribute('aria-pressed', String(name === view));
    });
    load();
  }
  function render(item) {
    var card = text(root, 'article', '', 'help-request help-request-status-' + item.status);
    card.dataset.requestId = item.id;
    var heading = text(card, 'div', '', 'help-request-heading');
    text(heading, 'h2', item.subject, 'h5');
    var stateLabel = states.find(function (state) { return state[0] === item.status; })[1];
    text(heading, 'span', stateLabel, 'badge help-request-status-pill ' + (item.status === 'new' ? 'text-bg-primary' : 'text-bg-secondary'));
    var category = {problem: 'Problem / help', access: 'Access request', feature: 'Feature suggestion'}[item.category] || item.category;
    var date = new Date(item.created_at);
    var when = Number.isNaN(date.getTime()) ? item.created_at : date.toLocaleString();
    text(card, 'p', category + ' · ' + (item.actor_full_name || item.actor_name) + ' · ' + when, 'help-request-meta small text-muted mt-2 mb-0');
    text(card, 'p', item.description, 'help-request-description');
    var details = text(card, 'details', '', 'help-request-details small text-muted');
    text(details, 'summary', 'Request and delivery details');
    var origin = item.source ? item.source.campus + ' · ' + item.source.instance_name + ' · ' + item.source.environment : 'Legacy request — source not recorded';
    text(details, 'p', origin, 'mt-2 mb-1');
    text(details, 'p', 'Request ' + item.id + (item.source ? ' · Installation ' + item.source.installation_id : ''), 'mb-1');
    text(details, 'p', item.deliveries.map(function (delivery) { return delivery.destination + ': ' + delivery.state + (delivery.last_error ? ' (' + delivery.last_error + ')' : ''); }).join(' · '), 'mb-0');
    var footer = text(card, 'div', '', 'help-request-footer');
    var label = text(footer, 'label', 'Status', 'form-label');
    var select = text(footer, 'select', '', 'form-select');
    select.id = 'help-state-' + item.id; label.htmlFor = select.id;
    states.forEach(function (state) { var option = text(select, 'option', state[1]); option.value = state[0]; });
    select.value = item.status;
    var feedback = text(footer, 'p', '', 'help-request-save-result small');
    feedback.setAttribute('role', 'status');
    select.addEventListener('change', async function () {
      var desired = select.value;
      select.disabled = true; feedback.textContent = 'Saving…';
      try {
        var response = await fetch('/api/admin/help-requests/' + item.id, {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({status: desired, revision: item.revision})});
        var data = await response.json();
        if (!response.ok || !data.ok) throw new Error(data.error || 'Unable to save.');
        window.dispatchEvent(new Event('tdeck:help-updated'));
        // Reload authoritative state; never file away a failed save.
        await load(desired === 'resolved' ? 'Saved. Request filed in Resolved.' : 'Saved. Request is in Active.');
      } catch (error) {
        select.value = item.status; feedback.textContent = error.message;
      } finally { select.disabled = false; }
    });
  }
  async function load(message) {
    var ticket = ++generation;
    root.textContent = ''; root.setAttribute('aria-busy', 'true');
    result.textContent = 'Loading requests…';
    older.disabled = newer.disabled = true;
    try {
      var response = await fetch('/api/admin/help-requests?view=' + view + '&offset=' + offset, {cache: 'no-store'});
      var data = await response.json();
      if (ticket !== generation) return;
      if (!response.ok || !data.ok) throw new Error(data.error || 'Unable to load intake.');
      if (!data.requests.length && offset > 0) { offset = Math.max(0, offset - 100); return load(message); }
      data.requests.forEach(render);
      if (!data.requests.length) text(root, 'p', view === 'resolved' ? 'No resolved requests.' : 'No active requests. You’re all caught up.', 'text-muted border rounded p-4');
      document.getElementById('help-active-count').textContent = data.counts.active;
      document.getElementById('help-resolved-count').textContent = data.counts.resolved;
      older.hidden = !data.has_more; newer.hidden = offset === 0;
      result.textContent = message || '';
    } catch (error) { if (ticket === generation) result.textContent = error.message; }
    finally { if (ticket === generation) { older.disabled = newer.disabled = false; root.setAttribute('aria-busy', 'false'); } }
  }
  document.getElementById('help-active').addEventListener('click', function () { choose('active'); });
  document.getElementById('help-resolved').addEventListener('click', function () { choose('resolved'); });
  document.getElementById('help-refresh').addEventListener('click', function () { offset = 0; window.dispatchEvent(new Event('tdeck:help-updated')); load(); });
  older.addEventListener('click', function () { offset += 100; load(); });
  newer.addEventListener('click', function () { offset = Math.max(0, offset - 100); load(); });
  load();
})();
