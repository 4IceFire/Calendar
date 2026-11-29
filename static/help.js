/* Submit-and-confirm only. Retain the same identity after an uncertain response. */
(function () {
  'use strict';
  var form = document.getElementById('help-form');
  if (!form) return;
  var category = document.getElementById('help-category');
  var subject = document.getElementById('help-subject');
  var description = document.getElementById('help-description');
  var result = document.getElementById('help-result');
  var button = form.querySelector('button');
  var key = form.getAttribute('data-key');
  var pending = null;
  function lock(value) { category.disabled = value; subject.readOnly = value; description.readOnly = value; }
  form.addEventListener('submit', async function (event) {
    event.preventDefault();
    if (button.disabled) return;
    pending = pending || {retry_key: key, category: category.value, subject: subject.value, description: description.value};
    button.disabled = true;
    lock(true);
    result.textContent = 'Saving…';
    try {
      var response = await fetch('/api/help/requests', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(pending)
      });
      var data = await response.json();
      if (!response.ok || data.ok !== true) {
        if (response.status >= 400 && response.status < 500 && response.status !== 409) { pending = null; lock(false); }
        throw new Error(data.error || 'Please retry.');
      }
      form.reset();
      pending = null;
      // Browser crypto; fail closed rather than reuse a completed identity.
      var bytes = new Uint8Array(16);
      window.crypto.getRandomValues(bytes);
      key = Array.prototype.map.call(bytes, function (b) { return ('0' + b.toString(16)).slice(-2); }).join('');
      lock(false);
      result.textContent = 'Your request has been saved.';
    } catch (error) {
      result.textContent = 'Save not confirmed. ' + (error.message || 'Retry this form.') + ' Retry without reloading to avoid a duplicate.';
    }
    button.disabled = false;
  });
})();
