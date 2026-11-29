(function initHelpSettings() {
  'use strict';
  const form = document.getElementById('help-settings-form');
  if (!form) return;
  const status = document.getElementById('help-settings-status');
  const save = document.getElementById('help-settings-save');
  const reload = document.getElementById('help-settings-reload');
  const fields = ['recipient_group_id', 'campus', 'instance_name', 'environment', 'admin_url', 'sender'];
  let revision = null;
  let busy = false;
  function show(data) {
    revision = data.settings.revision;
    const select = form.elements.recipient_group_id;
    select.textContent = '';
    let found = false;
    data.groups.forEach(function(group) {
      const option = document.createElement('option');
      option.value = group.id;
      option.textContent = group.name;
      select.appendChild(option);
      if (group.id === data.settings.recipient_group_id) found = true;
    });
    if (!found) {
      const missing = document.createElement('option');
      missing.value = '';
      missing.textContent = 'Selected group missing — choose a group';
      select.appendChild(missing);
    }
    fields.forEach(function(key) { form.elements[key].value = data.settings[key] === null ? '' : data.settings[key]; });
    document.getElementById('help-installation-id').textContent = data.settings.installation_id;
    document.getElementById('help-recipient-status').textContent = data.recipient_count + ' eligible recipient(s). ' + data.recipient_issues.join(' ');
  }
  async function request(method) {
    if (busy) return;
    busy = true;
    save.disabled = true;
    reload.disabled = true;
    try {
      const options = {method: method, cache: 'no-store'};
      if (method === 'PUT') {
        const body = {revision: revision};
        fields.forEach(function(key) { body[key] = form.elements[key].value; });
        body.recipient_group_id = Number(body.recipient_group_id);
        options.headers = {'Content-Type': 'application/json'};
        options.body = JSON.stringify(body);
      }
      const response = await fetch('/api/config/help-notifications', options);
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.error || 'Notification settings unavailable.');
      show(data);
      status.textContent = method === 'PUT' ? 'Notification settings saved. Email remains not connected; existing queued email is held, not readdressed.' : 'Settings loaded. Email not connected — pending IT setup.';
      save.disabled = false;
    } catch (error) {
      status.textContent = error.message + ' Your form is preserved. Reload current settings before saving again.';
    }
    busy = false;
    reload.disabled = false;
  }
  form.addEventListener('submit', function(event) { event.preventDefault(); request('PUT'); });
  reload.addEventListener('click', function() { request('GET'); });
  request('GET');
})();
