(function () {
  'use strict';
  var badge = document.getElementById('help-intake-alert-badge');
  if (!badge) return;
  var menuBadge = document.getElementById('help-intake-menu-badge');
  var busy = false;
  async function refresh() {
    if (busy) return;
    busy = true;
    try {
      var response = await fetch('/api/admin/help-requests/summary', {cache: 'no-store'});
      var data = await response.json();
      if (!response.ok || !data.ok || !Number.isInteger(data.counts.new) || data.counts.new < 0) throw new Error('Unavailable');
      var count = data.counts.new;
      [badge, menuBadge].forEach(function (node) {
        if (!node) return;
        node.textContent = count > 99 ? '99+' : String(count);
        node.classList.toggle('d-none', count === 0);
      });
      badge.setAttribute('aria-label', count + ' new Help request' + (count === 1 ? '' : 's'));
      badge.title = badge.getAttribute('aria-label');
    } catch (error) {
      [badge, menuBadge].forEach(function (node) { if (node) { node.classList.add('d-none'); node.textContent = ''; } });
      badge.removeAttribute('aria-label');
      badge.title = 'Help request count unavailable';
    } finally { busy = false; }
  }
  window.addEventListener('tdeck:help-updated', refresh);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) refresh(); });
  setInterval(function () { if (!document.hidden) refresh(); }, 15000);
  refresh();
})();
