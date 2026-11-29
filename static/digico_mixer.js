(function () {
  'use strict';

  const root = document.getElementById('digico-mixer');
  if (!root) return;

  const notice = document.getElementById('digico-mixer-notice');
  const picker = document.getElementById('digico-aux-picker');
  const auxGrid = document.getElementById('digico-aux-grid');
  const channelSection = document.getElementById('digico-channel-section');
  const channelGroups = document.getElementById('digico-channel-groups');
  const groupTabs = document.getElementById('digico-group-tabs');
  const auxChange = document.getElementById('digico-aux-change');
  const auxLabel = document.getElementById('digico-aux-current-label');
  const auxIcon = document.getElementById('digico-aux-current-icon');
  const connection = document.getElementById('digico-mixer-connection');
  const snapshot = document.getElementById('digico-snapshot');
  const retry = document.getElementById('digico-mixer-retry');
  const navbar = document.querySelector('.tdeck-navbar');
  const sticky = root.querySelector('.digico-mixer-sticky');
  const iconSystem = window.TDeckDigicoIcons;
  const CONTROL_SEND_INTERVAL_MS = 40;
  const INPUT_METER_POLL_MS = 250;
  const LEVEL_UNITY_SLIDER = 0.5;
  const LEVEL_UNITY_LEGACY_SLIDER = Math.pow(100, 0.9) / 100;

  function syncStickyOffset() {
    if (navbar) root.style.setProperty('--digico-navbar-height', `${navbar.getBoundingClientRect().height}px`);
  }
  syncStickyOffset();
  if (navbar && window.ResizeObserver) new ResizeObserver(syncStickyOffset).observe(navbar);
  else window.addEventListener('resize', syncStickyOffset);

  const state = {
    config: null,
    selectedAux: null,
    selectedGroup: null,
    groups: [],
    pollBusy: false,
    meterBusy: false,
    configBusy: false,
    channelControls: new Map(),
    activeControls: new Set(),
    controlSends: new Map(),
    lastRevision: null,
    mutationGeneration: 0,
    lastMeterRevision: null,
    errorSince: 0,
  };

  function showNotice(message, kind) {
    if (!message) {
      notice.textContent = '';
      notice.classList.add('d-none');
      return;
    }
    notice.className = `alert alert-${kind || 'secondary'}`;
    notice.textContent = message;
  }

  function setConnection(status) {
    const online = !!(status && status.connected);
    const running = !!(status && status.running);
    connection.className = `digico-connection ${online ? 'is-online' : (running ? 'is-waiting' : 'is-offline')}`;
    connection.innerHTML = '<span></span>' + (online ? ' Desk online' : (running ? ' Waiting for desk' : ' Desk offline'));
  }

  async function getJson(url, options) {
    const response = await fetch(url, {cache: 'no-store', ...(options || {})});
    let payload = {};
    try { payload = await response.json(); } catch (e) { /* handled below */ }
    if (!response.ok || payload.ok === false) {
      const error = new Error(payload.error || `Request failed (${response.status})`);
      error.status = response.status;
      throw error;
    }
    return payload;
  }

  function selectedAuxFromStorage(auxes) {
    let saved = '';
    try { saved = window.localStorage.getItem('tdeck.digico.aux') || ''; } catch (e) { /* ignore */ }
    return auxes.find(aux => String(aux.channel) === saved) || null;
  }

  function showPicker() {
    if (!state.selectedAux) {
      state.lastRevision = null;
      auxChange.classList.add('d-none');
      channelSection.classList.add('d-none');
    }
    picker.classList.remove('d-none');
    auxChange.setAttribute('aria-expanded', 'true');
    renderAuxPicker();
    if (state.selectedAux) {
      window.requestAnimationFrame(() => picker.scrollIntoView({behavior: 'smooth', block: 'start'}));
    }
  }

  function chooseAux(aux) {
    state.selectedAux = aux;
    state.lastRevision = null;
    try { window.localStorage.setItem('tdeck.digico.aux', String(aux.channel)); } catch (e) { /* ignore */ }
    root.style.setProperty('--digico-tint', aux.colour || '#3478f6');
    auxLabel.textContent = aux.label || `Aux ${aux.channel}`;
    const icon = iconSystem.normalize(aux.icon);
    auxIcon.textContent = '';
    auxIcon.classList.toggle('d-none', !icon);
    if (icon) auxIcon.appendChild(iconSystem.create(icon, 'digico-current-icon-image'));
    auxChange.classList.remove('d-none');
    auxChange.setAttribute('aria-expanded', 'false');
    picker.classList.add('d-none');
    channelSection.classList.remove('d-none');
    buildChannels(state.config ? state.config.channels : []);
    pollAuxState();
    pollInputMeters();
  }

  function renderAuxPicker() {
    auxGrid.textContent = '';
    const auxes = state.config ? (state.config.auxes || []) : [];
    if (!auxes.length) {
      const empty = document.createElement('div');
      empty.className = 'digico-config-empty';
      empty.textContent = 'No Personal Mix AUXes are available for this account.';
      auxGrid.appendChild(empty);
      return;
    }
    let previousGroup = '';
    for (const aux of auxes) {
      const group = String(aux.group || '').trim();
      if (group !== previousGroup) {
        const heading = document.createElement('h3');
        heading.className = 'digico-aux-group h6';
        heading.textContent = group || 'Ungrouped';
        auxGrid.appendChild(heading);
        previousGroup = group;
      }
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'digico-aux-tile';
      button.style.setProperty('--tile-tint', aux.colour || '#3478f6');
      const icon = iconSystem.normalize(aux.icon);
      if (icon) button.appendChild(iconSystem.create(icon, 'digico-aux-icon'));
      const text = document.createElement('span');
      text.textContent = aux.label || `Aux ${aux.channel}`;
      button.appendChild(text);
      button.addEventListener('click', () => chooseAux(aux));
      auxGrid.appendChild(button);
    }
  }

  function sliderToDb(value) {
    const v = Number(value);
    if (v <= 0) return -150;
    if (v <= LEVEL_UNITY_SLIDER) {
      const legacyPosition = (v / LEVEL_UNITY_SLIDER) * LEVEL_UNITY_LEGACY_SLIDER;
      return ((Math.log(legacyPosition * 100) / Math.log(100)) * 100) - 90;
    }
    return ((v - LEVEL_UNITY_SLIDER) / (1 - LEVEL_UNITY_SLIDER)) * 10;
  }

  function dbToSlider(db) {
    const value = Number(db);
    if (!Number.isFinite(value) || value <= -90) return 0;
    if (value <= 0) {
      const legacyPosition = Math.pow(100, (value + 90) / 100) / 100;
      return Math.max(0, Math.min(LEVEL_UNITY_SLIDER, (legacyPosition / LEVEL_UNITY_LEGACY_SLIDER) * LEVEL_UNITY_SLIDER));
    }
    return Math.max(LEVEL_UNITY_SLIDER, Math.min(1, LEVEL_UNITY_SLIDER + ((value / 10) * (1 - LEVEL_UNITY_SLIDER))));
  }

  function formatDb(db) {
    const value = Number(db);
    if (!Number.isFinite(value) || value <= -90) return '−∞';
    const displayValue = Math.abs(value) < 0.05 ? 0 : value;
    return `${displayValue > 0 ? '+' : ''}${displayValue.toFixed(1)} dB`;
  }

  function formatPan(value) {
    const pan = Number(value);
    if (!Number.isFinite(pan) || Math.abs(pan - .5) < .015) return 'C';
    const amount = Math.round(Math.abs(pan - .5) * 200);
    return `${pan < .5 ? 'L' : 'R'} ${amount}`;
  }

  function updateSliderVisual(input, valueLabel, field) {
    input.style.setProperty('--value', `${Number(input.value) * 100}%`);
    valueLabel.textContent = field === 'level' ? formatDb(sliderToDb(input.value)) : formatPan(input.value);
  }

  function controlSendState(key) {
    if (!state.controlSends.has(key)) {
      state.controlSends.set(key, {
        inFlight: false,
        queued: null,
        timer: null,
        lastSentAt: 0,
      });
    }
    return state.controlSends.get(key);
  }

  function scheduleControlSend(key, immediate) {
    const entry = controlSendState(key);
    if (entry.inFlight || entry.timer || !entry.queued) return;
    const elapsed = Date.now() - Number(entry.lastSentAt || 0);
    const delay = immediate ? 0 : Math.max(0, CONTROL_SEND_INTERVAL_MS - elapsed);
    if (delay <= 0) {
      flushControlSend(key);
      return;
    }
    entry.timer = window.setTimeout(() => {
      entry.timer = null;
      flushControlSend(key);
    }, delay);
  }

  async function flushControlSend(key) {
    const entry = controlSendState(key);
    if (entry.inFlight || !entry.queued) return;
    const change = entry.queued;
    entry.queued = null;
    entry.inFlight = true;
    state.mutationGeneration += 1;
    if (change.field === 'pan' && state.config && state.config.provider === 'dlive' && state.selectedAux && Number(state.selectedAux.channel) === change.aux) {
      const controls = state.channelControls.get(change.channel);
      if (controls && controls.pan) {
        controls.pan.input.disabled = true;
        controls.pan.value.textContent = 'Pending…';
        if (controls.pan.readiness) controls.pan.readiness.textContent = 'Pan pending observed confirmation';
      }
    }
    entry.lastSentAt = Date.now();
    try {
      await getJson(`/api/digico/aux/${change.aux}/channel/${change.channel}/${change.field}`, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({value: change.value, final: change.final}),
      });
    } catch (error) {
      if (change.field === 'pan' && state.config && state.config.provider === 'dlive') entry.queued = null;
      showNotice(error.message || 'Could not send the mix change.', 'danger');
    } finally {
      entry.inFlight = false;
      state.mutationGeneration += 1;
      if (change.field === 'pan') pollAuxState();
      if (entry.queued) scheduleControlSend(key, !!entry.queued.final);
    }
  }

  function sendControl(channel, field, rawValue, final) {
    if (!state.selectedAux) return;
    // Experimental pan sends only deliberate final changes, never drag previews.
    if (field === 'pan' && state.config && state.config.provider === 'dlive' && !final) return;
    const key = `${state.selectedAux.channel}:${channel}:${field}`;
    const entry = controlSendState(key);
    entry.queued = {
      aux: Number(state.selectedAux.channel),
      channel: Number(channel),
      field,
      value: field === 'level' ? sliderToDb(rawValue) : Number(rawValue),
      final: !!final,
    };
    if (final && entry.timer) {
      window.clearTimeout(entry.timer);
      entry.timer = null;
    }
    scheduleControlSend(key, !!final);
  }

  function buildControl(channel, field, initialValue) {
    const control = document.createElement('div');
    control.className = `digico-control ${field === 'pan' ? 'digico-pan-control' : ''}`;
    const label = document.createElement('label');
    label.className = 'digico-control-label';
    const title = document.createElement('span');
    title.textContent = field === 'level' ? 'Level' : 'Pan';
    const value = document.createElement('span');
    value.className = 'digico-value';
    label.append(title, value);
    const input = document.createElement('input');
    input.className = 'digico-range';
    input.type = 'range';
    input.min = '0';
    input.max = '1';
    input.step = '.001';
    input.value = field === 'level' ? dbToSlider(initialValue) : (Number.isFinite(Number(initialValue)) ? Number(initialValue) : .5);
    const activeKey = `${channel}:${field}`;
    const start = () => state.activeControls.add(activeKey);
    const finish = () => {
      sendControl(channel, field, input.value, true);
      window.setTimeout(() => state.activeControls.delete(activeKey), 250);
    };
    input.addEventListener('pointerdown', start);
    input.addEventListener('touchstart', start, {passive: true});
    input.addEventListener('input', () => {
      updateSliderVisual(input, value, field);
      sendControl(channel, field, input.value, false);
    });
    input.addEventListener('change', finish);
    input.addEventListener('dblclick', () => {
      input.value = field === 'level' ? dbToSlider(0) : .5;
      updateSliderVisual(input, value, field);
      finish();
    });
    label.htmlFor = `digico-${field}-${channel}`;
    input.id = label.htmlFor;
    updateSliderVisual(input, value, field);
    const capabilities = state.config && state.config.capabilities;
    if (capabilities && capabilities[field] === false) {
      input.disabled = true;
      input.title = 'Unavailable with this mixer provider';
      value.textContent = 'Unavailable';
    } else if (state.config && state.config.provider === 'dlive') {
      input.disabled = true;
      value.textContent = 'Awaiting desk';
    }
    control.append(label, input);
    let readiness = null;
    if (field === 'pan' && state.config && state.config.provider === 'dlive') {
      readiness = document.createElement('small');
      readiness.className = 'digico-pan-readiness';
      readiness.setAttribute('role', 'status');
      readiness.textContent = 'L / C / R — awaiting verified AUX identity';
      control.appendChild(readiness);
    }
    return {element: control, input, value, readiness, expiresAt: 0};
  }

  function updateSendToggle(control, sendOn) {
    const known = typeof sendOn === 'boolean';
    if (known) control.sendOn = sendOn;
    control.button.disabled = !known || control.busy;
    control.button.classList.toggle('is-on', known && sendOn);
    control.button.classList.toggle('is-off', known && !sendOn);
    control.button.classList.toggle('is-loading', !known);
    control.button.textContent = known ? (sendOn ? 'Unmuted' : 'Muted') : 'Loading…';
    const channelName = control.channel.label || `Channel ${control.channel.channel}`;
    control.button.setAttribute(
      'aria-label',
      known
        ? `${channelName}: ${sendOn ? 'unmuted' : 'muted'}. Select to ${sendOn ? 'mute' : 'unmute'}.`
        : `${channelName}: loading mute state.`,
    );
    control.button.setAttribute('aria-pressed', known && sendOn ? 'true' : 'false');
  }

  function buildSendToggle(channel) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'digico-send-toggle is-loading';
    const control = {button, channel, sendOn: null, busy: false, holdUntil: 0};
    updateSendToggle(control, channel.sendOn);
    button.addEventListener('click', async () => {
      if (!state.selectedAux || control.busy || typeof control.sendOn !== 'boolean') return;
      const previous = control.sendOn;
      const next = !previous;
      const aux = Number(state.selectedAux.channel);
      control.busy = true;
      control.holdUntil = Date.now() + 750;
      updateSendToggle(control, next);
      try {
        const payload = await getJson(`/api/digico/aux/${aux}/channel/${channel.channel}/on`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({value: next, final: true}),
        });
        control.busy = false;
        updateSendToggle(control, !!payload.value);
      } catch (error) {
        control.busy = false;
        updateSendToggle(control, previous);
        showNotice(error.message || 'Could not change the channel mute state.', 'danger');
      }
    });
    return control;
  }

  function selectGroup(key, reveal) {
    state.selectedGroup = key;
    for (const group of state.groups) {
      const selected = group.key === key;
      group.tab.setAttribute('aria-selected', String(selected));
      group.tab.tabIndex = selected ? 0 : -1;
      group.panel.hidden = !selected;
    }
    if (reveal) {
      const offset = channelSection.getBoundingClientRect().top - sticky.getBoundingClientRect().bottom;
      if (offset < 0) window.scrollBy(0, offset);
    }
  }

  function buildInputMeter(channel) {
    const element = document.createElement('div');
    element.className = 'digico-input-meter';
    element.setAttribute('role', 'meter');
    element.setAttribute('aria-valuemin', '0');
    element.setAttribute('aria-valuemax', '100');
    const label = document.createElement('span');
    label.className = 'digico-input-meter-label';
    label.textContent = 'Input';
    const track = document.createElement('span');
    track.className = 'digico-input-meter-track';
    const fill = document.createElement('span');
    fill.className = 'digico-input-meter-fill';
    track.appendChild(fill);
    element.append(label, track);
    const control = {element, fill, channel};
    updateInputMeter(control, null);
    return control;
  }

  function updateInputMeter(control, rawValue) {
    const value = Number(rawValue);
    const known = rawValue !== null && rawValue !== undefined && Number.isFinite(value);
    const percent = known ? Math.max(0, Math.min(100, value)) : 0;
    control.fill.style.width = `${percent}%`;
    control.element.classList.toggle('is-active', known);
    control.element.classList.toggle('is-warm', known && percent >= 75);
    control.element.classList.toggle('is-hot', known && percent >= 92);
    const channelName = control.channel.label || `Channel ${control.channel.channel}`;
    if (known) {
      control.element.setAttribute('aria-valuenow', percent.toFixed(1));
      control.element.setAttribute('aria-valuetext', `${channelName} input signal ${Math.round(percent)} percent`);
    } else {
      control.element.removeAttribute('aria-valuenow');
      control.element.setAttribute('aria-valuetext', `${channelName} input signal unavailable`);
    }
  }

  function buildChannels(channels) {
    state.channelControls.clear();
    channelGroups.textContent = '';
    groupTabs.textContent = '';
    state.groups = [];
    const sections = [];
    const titleCounts = new Map();
    const capabilities = (state.config && state.config.capabilities) || {};
    let section = null;
    let previousHeading = '';
    for (const channel of channels || []) {
      const headingText = String(channel.group || '').trim();
      if (Object.prototype.hasOwnProperty.call(channel, 'groupId')) {
        const key = JSON.stringify(['group', channel.groupId]);
        if (!section || section.key !== key) {
          section = {title: headingText || 'Ungrouped', key, channels: []};
          sections.push(section);
        }
        section.channels.push(channel);
        continue;
      }
      if ((headingText && headingText !== previousHeading) || !section) {
        const title = headingText || 'Inputs';
        const occurrence = (titleCounts.get(title) || 0) + 1;
        titleCounts.set(title, occurrence);
        section = {title, key: JSON.stringify([title, occurrence]), channels: []};
        sections.push(section);
      }
      section.channels.push(channel);
      previousHeading = headingText;
    }

    groupTabs.classList.toggle('d-none', !sections.length);
    if (!sections.length) {
      const empty = document.createElement('p');
      empty.className = 'digico-config-empty';
      empty.textContent = 'No enabled inputs are available for this mix.';
      channelGroups.appendChild(empty);
      state.selectedGroup = null;
    }
    for (const channelSectionData of sections) {
      // DOM IDs are independent of operator-supplied section text.
      const sectionId = state.groups.length;
      const group = document.createElement('div');
      group.className = 'digico-channel-group';
      group.id = `digico-panel-${sectionId}`;
      group.setAttribute('role', 'tabpanel');
      group.setAttribute('aria-labelledby', `digico-tab-${sectionId}`);
      group.tabIndex = 0;
      const heading = document.createElement('button');
      heading.type = 'button';
      heading.className = 'digico-group-tab';
      heading.id = `digico-tab-${sectionId}`;
      heading.setAttribute('role', 'tab');
      heading.setAttribute('aria-controls', group.id);
      const headingLabel = document.createElement('span');
      headingLabel.textContent = channelSectionData.title;
      const count = document.createElement('span');
      count.className = 'digico-channel-group-count';
      count.textContent = `${channelSectionData.channels.length} input${channelSectionData.channels.length === 1 ? '' : 's'}`;
      heading.append(headingLabel, count);
      groupTabs.appendChild(heading);
      state.groups.push({key: channelSectionData.key, tab: heading, panel: group});
      heading.addEventListener('click', () => selectGroup(channelSectionData.key, true));
      const list = document.createElement('div');
      list.className = 'digico-channel-list';
      group.appendChild(list);
      channelGroups.appendChild(group);

      for (const channel of channelSectionData.channels) {
        const row = document.createElement('div');
        row.className = `digico-channel ${state.selectedAux && state.selectedAux.stereo && capabilities.pan !== false ? 'is-stereo' : ''}`;
        const name = document.createElement('div');
        name.className = 'digico-channel-name';
        const icon = iconSystem.normalize(channel.icon);
        if (icon) name.appendChild(iconSystem.create(icon, 'digico-channel-icon'));
        const nameText = document.createElement('span');
        nameText.textContent = channel.label || `Channel ${channel.channel}`;
        name.appendChild(nameText);
        const identity = document.createElement('div');
        identity.className = 'digico-channel-identity';
        const meter = capabilities.inputMeters === false ? null : buildInputMeter(channel);
        const send = capabilities.sendOn === false ? null : buildSendToggle(channel);
        identity.appendChild(name);
        if (meter) identity.appendChild(meter.element);
        if (send) identity.appendChild(send.button);
        const level = buildControl(channel.channel, 'level', channel.level);
        row.append(identity, level.element);
        let pan = null;
        if (state.selectedAux && state.selectedAux.stereo && capabilities.pan !== false) {
          pan = buildControl(channel.channel, 'pan', channel.pan);
          row.appendChild(pan.element);
        }
        state.channelControls.set(Number(channel.channel), {send, meter, level, pan});
        list.appendChild(row);
      }
    }
    const selected = state.groups.find(group => group.key === state.selectedGroup) || state.groups[0];
    if (selected) selectGroup(selected.key);
  }

  function applyAuxState(payload) {
    if (Number.isFinite(Number(payload.revision))) state.lastRevision = Number(payload.revision);
    setConnection(payload.status || {});
    snapshot.textContent = payload.snapshot ? `Snapshot: ${payload.snapshot}` : '';
    for (const channel of payload.channels || []) {
      const controls = state.channelControls.get(Number(channel.channel));
      if (!controls) continue;
      if (state.config && state.config.provider === 'dlive') {
        controls.level.input.disabled = channel.level == null || channel.stale === true;
        if (controls.level.input.disabled) controls.level.value.textContent = 'Stale / unavailable';
      }
      if (controls.send && typeof channel.sendOn === 'boolean' && !controls.send.busy && Date.now() >= controls.send.holdUntil) {
        updateSendToggle(controls.send, channel.sendOn);
      }
      if (channel.level !== null && !state.activeControls.has(`${channel.channel}:level`)) {
        controls.level.input.value = dbToSlider(channel.level);
        updateSliderVisual(controls.level.input, controls.level.value, 'level');
      }
      if (controls.pan && state.config && state.config.provider === 'dlive') {
        const pending = state.controlSends.get(`${state.selectedAux.channel}:${channel.channel}:pan`);
        const busy = !!(pending && (pending.inFlight || pending.queued));
        controls.pan.input.disabled = busy || channel.panAvailable !== true || channel.pan == null || channel.panStale === true;
        controls.pan.input.title = channel.panReadiness || 'Pan unavailable';
        controls.pan.expiresAt = performance.now() + Math.max(0, Math.min(1000, Number(channel.panFreshForMs || 0) - Number(channel.panAgeMs || 0)));
        if (controls.pan.readiness) controls.pan.readiness.textContent = channel.panLastError || (busy || channel.panPending ? 'Pan pending observed confirmation' : channel.panReadiness);
        if (busy || channel.panPending) controls.pan.value.textContent = 'Pending…';
        else if (channel.pan == null) controls.pan.value.textContent = 'Unavailable';
        if (busy) continue;
      }
      if (controls.pan && channel.pan !== null && !state.activeControls.has(`${channel.channel}:pan`)) {
        controls.pan.input.value = Number(channel.pan);
        updateSliderVisual(controls.pan.input, controls.pan.value, 'pan');
      }
    }
    updateStatusNotice(payload.status || {});
  }

  function updateStatusNotice(status) {
    if (status.pollingWarning) {
      showNotice(status.pollingWarning, 'warning');
    } else if (status.connected) {
      state.errorSince = 0;
      showNotice('');
    } else if (!state.errorSince) {
      state.errorSince = Date.now();
    } else if ((Date.now() - state.errorSince) > 4000) {
      showNotice('TDeck is running, but the desk is not replying. Your controls will remain available while it reconnects.', 'warning');
    }
  }

  function applyInputMeters(payload) {
    if (Number.isFinite(Number(payload.revision))) state.lastMeterRevision = Number(payload.revision);
    for (const channel of payload.channels || []) {
      const controls = state.channelControls.get(Number(channel.channel));
      if (controls && controls.meter) updateInputMeter(controls.meter, channel.meter);
    }
  }

  async function pollInputMeters() {
    if (state.config && state.config.capabilities && state.config.capabilities.inputMeters === false) return;
    if (state.meterBusy || !state.selectedAux || document.hidden) return;
    state.meterBusy = true;
    try {
      const revisionQuery = Number.isFinite(state.lastMeterRevision)
        ? `?revision=${encodeURIComponent(state.lastMeterRevision)}`
        : '';
      const payload = await getJson(`/api/digico/input-meters${revisionQuery}`);
      if (!payload.unchanged) applyInputMeters(payload);
    } catch (error) {
      // Metering is an enhancement; a meter error must not interrupt mix controls.
    } finally {
      state.meterBusy = false;
    }
  }

  async function pollAuxState() {
    if (state.pollBusy || !state.selectedAux || document.hidden) return;
    const selectedAux = Number(state.selectedAux.channel);
    state.pollBusy = true;
    const generation = state.mutationGeneration;
    try {
      const revisionQuery = Number.isFinite(state.lastRevision) ? `?revision=${encodeURIComponent(state.lastRevision)}` : '';
      const payload = await getJson(`/api/digico/aux/${selectedAux}/state${revisionQuery}`);
      if (!state.selectedAux || Number(state.selectedAux.channel) !== selectedAux || generation !== state.mutationGeneration) return;
      if (payload.unchanged) {
        setConnection(payload.status || {});
        updateStatusNotice(payload.status || {});
        return;
      }
      applyAuxState(payload);
    } catch (error) {
      setConnection({running: false, connected: false});
      showNotice(error.status === 401 ? 'Your session has expired. Sign in again to continue mixing.' : (error.message || 'Could not load this mix.'), 'danger');
    } finally {
      state.pollBusy = false;
    }
  }

  async function loadConfig(forcePicker) {
    if (state.configBusy) return;
    state.configBusy = true;
    try {
      const payload = await getJson('/api/digico/mixer/config');
      state.config = payload;
      setConnection(payload.status || {});
      snapshot.textContent = payload.snapshot ? `Snapshot: ${payload.snapshot}` : '';
      const auxes = payload.auxes || [];
      const current = state.selectedAux ? auxes.find(aux => Number(aux.channel) === Number(state.selectedAux.channel)) : null;
      if (forcePicker || (!current && !state.selectedAux)) {
        const saved = forcePicker ? null : selectedAuxFromStorage(auxes);
        if (saved) chooseAux(saved);
        else showPicker();
      } else if (current) {
        state.selectedAux = current;
      } else {
        showPicker();
      }
      if (!auxes.length) showNotice('No enabled AUXes are available. Ask a TDeck administrator to check desk discovery, AUX setup and your group permissions.', 'warning');
      else updateStatusNotice(payload.status || {});
    } catch (error) {
      setConnection({running: false, connected: false});
      showNotice(error.status === 401 ? 'Your session has expired. Sign in again to continue.' : (error.message || 'Could not load the desk configuration.'), 'danger');
      picker.classList.remove('d-none');
    } finally {
      state.configBusy = false;
    }
  }

  groupTabs.addEventListener('keydown', event => {
    const index = state.groups.findIndex(group => group.tab === event.target);
    if (index < 0) return;
    let next;
    if (event.key === 'ArrowRight') next = (index + 1) % state.groups.length;
    else if (event.key === 'ArrowLeft') next = (index + state.groups.length - 1) % state.groups.length;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = state.groups.length - 1;
    else return;
    event.preventDefault();
    const group = state.groups[next];
    selectGroup(group.key, true);
    group.tab.focus({preventScroll: true});
    group.tab.scrollIntoView({block: 'nearest', inline: 'nearest'});
  });

  auxChange.addEventListener('click', showPicker);
  retry.addEventListener('click', () => loadConfig(false));
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) {
      loadConfig(false);
      pollAuxState();
      pollInputMeters();
    }
  });

  loadConfig(false);
  window.setInterval(pollAuxState, 750);
  window.setInterval(() => {
    if (!state.config || state.config.provider !== 'dlive') return;
    for (const controls of state.channelControls.values()) {
      if (controls.pan && performance.now() >= controls.pan.expiresAt) {
        controls.pan.input.disabled = true;
        if (controls.pan.readiness) controls.pan.readiness.textContent = 'Awaiting fresh verified pan feedback';
      }
    }
  }, 200);
  window.setInterval(pollInputMeters, INPUT_METER_POLL_MS);
  window.setInterval(() => loadConfig(false), 30000);
})();
