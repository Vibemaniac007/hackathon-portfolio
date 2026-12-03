// Shared by the staff console and the patient screen: polling, actions, escaping, route stepper.
const STAGES = ['Pick-up', 'Prepare', 'CT'];

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

async function act(action, extra = {}) {
  const res = await fetch('/api/action', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action, ...extra }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) { toast(body.error || 'Action failed'); return null; }
  return body;
}

function toast(message) {
  let el = document.getElementById('toast');
  if (!el) {
    el = document.createElement('div');
    el.id = 'toast';
    el.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);background:#0f1e2a;color:#fff;' +
      'padding:10px 16px;border-radius:10px;font-size:14px;z-index:20;transition:opacity .3s;max-width:90vw';
    document.body.appendChild(el);
  }
  el.textContent = message;
  el.style.opacity = 1;
  clearTimeout(el._t);
  el._t = setTimeout(() => { el.style.opacity = 0; }, 2600);
}

function poll(render, interval = 400) {
  let failures = 0;
  const tick = async () => {
    try {
      const res = await fetch('/api/state', { cache: 'no-store' });
      if (!res.ok) throw new Error(res.status);
      failures = 0;
      render(await res.json(), true);
    } catch (e) {
      if (++failures === 3) render(null, false);
    }
    setTimeout(tick, interval);
  };
  tick();
}

function stepper(s, { stageNames = true } = {}) {
  const parts = [];
  s.route.forEach((place, i) => {
    const cls = !s.patient ? '' : i < s.stop ? 'done' : i === s.stop ? 'current' : '';
    if (i) {
      const moving = s.patient && i === s.stop + 1 && ['GUIDING_ACTIVE'].includes(s.state);
      parts.push(`<div class="bar ${i <= s.stop ? 'done' : moving ? 'active' : ''}"></div>`);
    }
    parts.push(`<div class="step ${cls}"><span class="node"></span>${stageNames ? `<span class="name">${STAGES[i]}</span>` : ''}<span class="place">${esc(place)}</span></div>`);
  });
  return `<div class="stepper">${parts.join('')}</div>`;
}
