(function () {
  'use strict';
  var root = document.getElementById('help-requests');
  if (!root) return;
  var result = document.getElementById('help-admin-result');
  function text(parent, tag, value, className) {
    var node = document.createElement(tag); node.textContent = value;
    if (className) node.className = className;
    parent.appendChild(node); return node;
  }
  var offset = 0;
  var older = document.createElement('button');
  older.type = 'button'; older.className = 'btn btn-outline-secondary mt-3'; older.textContent = 'Older requests';
  older.hidden = true; root.parentNode.appendChild(older);
  older.addEventListener('click', function () { offset += 100; load(); });
  async function load() {
    older.disabled = true;
    try {
      var response = await fetch('/api/admin/help-requests?offset=' + offset);
      var data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.error || 'Unable to load intake.');
      root.textContent = '';
      if (!data.requests.length) text(root, 'p', 'No requests yet.');
      data.requests.forEach(function (item) {
        var card = text(root, 'article', '', 'help-request card card-body');
        text(card, 'h2', item.subject, 'h5');
        text(card, 'p', item.category + ' · ' + item.actor_name + ' · ' + item.created_at, 'small text-muted');
        var origin = item.source ? item.source.campus + ' · ' + item.source.instance_name + ' · ' + item.source.environment + ' · Installation ' + item.source.installation_id : 'Legacy request — source not recorded';
        var originLine = text(card, 'p', origin, 'small text-muted');
        originLine.style.overflowWrap = 'anywhere';
        var description = text(card, 'p', item.description);
        description.style.whiteSpace = 'pre-wrap'; description.style.overflowWrap = 'anywhere';
        text(card, 'p', item.deliveries.map(function (d) {
          return d.destination + ': ' + d.state + (d.last_error ? ' (' + d.last_error + ')' : '');
        }).join(' · '), 'small');
        var label = text(card, 'label', 'Status', 'form-label');
        var select = document.createElement('select');
        select.id = 'help-state-' + item.id; select.className = 'form-select'; label.htmlFor = select.id;
        [['new', 'New'], ['in_progress', 'In progress'], ['resolved', 'Resolved']].forEach(function (option) {
          var node = text(select, 'option', option[1]); node.value = option[0];
        });
        select.value = item.status; card.appendChild(select);
        select.addEventListener('change', async function () {
          select.disabled = true; result.textContent = 'Saving…';
          try {
            var saved = await fetch('/api/admin/help-requests/' + item.id, {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({status: select.value, revision: item.revision})});
            var body = await saved.json();
            if (!saved.ok || !body.ok) throw new Error(body.error || 'Unable to save.');
            item.revision += 1; item.status = select.value; result.textContent = 'Saved.';
          } catch (error) { select.value = item.status; result.textContent = error.message; }
          select.disabled = false;
        });
      });
      older.hidden = data.requests.length < 100;
    } catch (error) { result.textContent = error.message; }
    older.disabled = false;
  }
  document.getElementById('help-refresh').addEventListener('click', function () { offset = 0; load(); });
  load();
})();
