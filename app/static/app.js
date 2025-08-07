const api = {
  async getDevices() {
    const res = await fetch('/api/devices');
    return res.json();
  },
  async addDevice(name, type) {
    const res = await fetch('/api/devices', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, type }),
    });
    return res.json();
  },
  async setState(deviceId, key, value) {
    const res = await fetch(`/api/devices/${deviceId}/state`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ key, value }),
    });
    return res.json();
  },
  async getRules() {
    const res = await fetch('/api/rules');
    return res.json();
  },
  async addRule(when, then) {
    const res = await fetch('/api/rules', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ when, then }),
    });
    return res.json();
  },
};

function $(sel) { return document.querySelector(sel); }
function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') e.className = v; else e.setAttribute(k, v);
  }
  for (const c of children) e.append(c);
  return e;
}

const state = {
  devices: [],
  rules: [],
};

function renderDevices() {
  const container = $('#device-list');
  container.innerHTML = '';
  for (const d of state.devices) {
    const header = el('div', { class: 'device-header' }, `${d.name} (${d.type})`, el('code', {}, ` #${d.id}`));
    const stateDiv = el('div', { class: 'device-state' }, JSON.stringify(d.state ?? {}));
    const form = el('form', { class: 'state-form' });
    const keyInput = el('input', { placeholder: 'key', required: 'true' });
    const valInput = el('input', { placeholder: 'value', required: 'true' });
    const btn = el('button', { type: 'submit' }, 'Set State');
    form.append(keyInput, valInput, btn);
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const key = keyInput.value.trim();
      let value = valInput.value.trim();
      if (value === 'true') value = true;
      else if (value === 'false') value = false;
      else if (!Number.isNaN(Number(value))) value = Number(value);
      await api.setState(d.id, key, value);
      keyInput.value = '';
      valInput.value = '';
    });

    const card = el('div', { class: 'device-card' }, header, stateDiv, form);
    container.append(card);
  }
}

function renderRules() {
  const container = $('#rule-list');
  container.innerHTML = '';
  for (const r of state.rules) {
    const item = el('div', { class: 'rule-item' }, `IF ${r.when.device_id}.${r.when.key} ${r.when.op} ${JSON.stringify(r.when.value)} THEN ${r.then.device_id}.${r.then.key} := ${JSON.stringify(r.then.value)}`);
    container.append(item);
  }
}

function logEvent(obj) {
  const pre = $('#event-log');
  const line = `[${new Date().toLocaleTimeString()}] ${JSON.stringify(obj)}\n`;
  pre.textContent = line + pre.textContent;
}

async function init() {
  // Initial data
  state.devices = await api.getDevices();
  state.rules = await api.getRules();
  renderDevices();
  renderRules();

  // Add device form
  $('#add-device-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const name = $('#device-name').value.trim();
    const type = $('#device-type').value.trim();
    if (!name || !type) return;
    const d = await api.addDevice(name, type);
    $('#device-name').value = '';
    $('#device-type').value = '';
  });

  // Add rule form
  $('#add-rule-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const when = {
      device_id: $('#when-device-id').value.trim(),
      key: $('#when-key').value.trim(),
      op: $('#when-op').value,
      value: coerce($('#when-value').value.trim()),
    };
    const then = {
      device_id: $('#then-device-id').value.trim(),
      key: $('#then-key').value.trim(),
      value: coerce($('#then-value').value.trim()),
    };
    const r = await api.addRule(when, then);
    // Clear inputs
    $('#when-device-id').value = '';
    $('#when-key').value = '';
    $('#when-value').value = '';
    $('#then-device-id').value = '';
    $('#then-key').value = '';
    $('#then-value').value = '';
  });

  function coerce(v) {
    if (v === 'true') return true;
    if (v === 'false') return false;
    if (!Number.isNaN(Number(v))) return Number(v);
    return v;
  }

  // WebSocket
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  const ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.addEventListener('message', (ev) => {
    const msg = JSON.parse(ev.data);
    logEvent(msg);
    switch (msg.type) {
      case 'snapshot':
        state.devices = msg.devices ?? state.devices;
        state.rules = msg.rules ?? state.rules;
        renderDevices();
        renderRules();
        break;
      case 'device_created':
        state.devices.push(msg.device);
        renderDevices();
        break;
      case 'device_state_updated':
        {
          const d = state.devices.find(x => x.id === msg.device_id);
          if (d) {
            if (!d.state) d.state = {};
            d.state[msg.key] = msg.value;
            renderDevices();
          }
        }
        break;
      case 'rule_created':
        state.rules.push(msg.rule);
        renderRules();
        break;
      case 'rules_triggered':
        // Just logged by logEvent
        break;
    }
  });
}

window.addEventListener('DOMContentLoaded', init);