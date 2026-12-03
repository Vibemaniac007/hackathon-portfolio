// Staff console: renders /api/state; every button carries data-act and is handled by one delegate.
const STATE_PILL = {
  IDLE: ['Idle', ''], IDENTIFYING: ['Scanning face', 'violet'], CONSENT: ['Awaiting consent', 'violet'], REGISTERING: ['Registering face', 'teal'],
  CONFIRM_IDENTITY: ['Confirm identity', 'amber'], IDENTITY_BLOCKED: ['Identity blocked', 'red'],
  GUIDING_ACTIVE: ['Guiding', 'teal'], PATIENT_LOST_ALERT: ['Patient lost', 'amber'],
  AT_CHANGING_ROOM: ['At changing room', 'teal'], AT_CT_ROOM: ['At CT room', 'teal'], TRIP_COMPLETE: ['Trip complete', 'green'],
};
const $ = id => document.getElementById(id);

// Replace markup only when it changed, so a button is never swapped out mid-click.
function setHTML(el, html) {
  if (el._html !== html) { el._html = html; el.innerHTML = html; }
}
function pill(el, text, tone) {
  el.textContent = text;
  el.className = `pill dot ${tone || ''}`;
}
function initials(name) {
  return esc(name.split(/\s+/).map(w => w[0]).join('').slice(0, 2).toUpperCase());
}
const btn = (label, act, { cls = '', disabled = false, data = {} } = {}) =>
  `<button class="btn ${cls}" data-act="${act}" ${Object.entries(data).map(([k, v]) => `data-${k}="${esc(v)}"`).join(' ')} ${disabled ? 'disabled' : ''}>${label}</button>`;

function renderAppointments(s) {
  const free = ['IDLE', 'TRIP_COMPLETE'].includes(s.state);
  $('apptDate').textContent = s.appointments[0]?.date || '';
  setHTML($('appointments'), s.appointments.map(a => `
    <div class="appt ${a.status === 'active' ? 'active' : ''}">
      <span class="time">${esc(a.time)}</span>
      <div class="who"><b>${esc(a.name)}</b> <span class="muted">· ${esc(a.patient_id)}</span>
        <small>${esc(a.room)}${a.language ? ' · ' + esc(a.language) : ''}</small></div>
      ${a.status === 'active' ? '<span class="pill">Active</span>'
        : a.status === 'done' ? '<span class="pill green">Done</span>'
        : btn('Start', 'start', { cls: 'small primary', disabled: !free, data: { appt: a.id } })}
    </div>`).join('') || '<div class="empty">No appointments in data/appointments.csv</div>');
  $('mStart').disabled = !free;
}

function patientLine(s) {
  const p = s.patient;
  const where = {
    IDENTIFYING: 'scanning face with USB camera', CONSENT: 'asking for photo consent', REGISTERING: 'registering face', CONFIRM_IDENTITY: 'awaiting identity confirmation',
    IDENTITY_BLOCKED: 'identity blocked', AT_CHANGING_ROOM: 'at Changing Room', AT_CT_ROOM: `at ${s.route[2]}`,
    TRIP_COMPLETE: 'trip complete',
  }[s.state] || `heading to ${s.next_stop}`;
  return [p.patient_id, where, s.lost_count ? `lost ${s.lost_count}×` : '', p.registered ? '' : 'not registered']
    .filter(Boolean).map(esc).join(' · ');
}

function contextBlock(s) {
  const v = s.vision;
  switch (s.state) {
    case 'CONSENT':
      return `<div class="inline-actions">Waiting for the patient on the patient screen — or record their answer:
        ${btn('Patient said yes', 'consent', { cls: 'small', data: { accepted: 1 } })}
        ${btn('Patient said no', 'consent', { cls: 'small', data: { accepted: 0 } })}</div>`;
    case 'IDENTIFYING': {
      const d = s.detected;
      const seen = !d ? 'No face matched yet.'
        : d.patient_id ? `<span style="color:var(--red)">Detected <b>${esc(d.name)}</b> (${esc(d.patient_id)}, ${d.score.toFixed(2)}) — not ${esc(s.patient.name)}.</span>`
        : `Face not recognised (best ${d.score.toFixed(2)}).`;
      return `<div class="inline-actions">Scanning the USB camera against ${s.appointments.length} registered patients — matching frames ${v.matching}/${v.match_target}. ${seen}
        ${s.auto_confirm ? 'Guiding starts automatically on a match.' : 'Staff confirm after a match.'}</div>`;
    }
    case 'REGISTERING':
      return `<div class="inline-actions">Capturing face ${v.registering}/${v.register_target} from the front camera — patient alone, centred, looking at the robot.</div>`;
    case 'CONFIRM_IDENTITY': {
      const id = s.identity || {};
      const text = id.score == null
        ? 'No registered photo for this patient — check the ID wristband before confirming.'
        : `Similarity to registered photo <b>${id.score.toFixed(2)}</b> (threshold ${v.threshold.toFixed(2)}) — ${id.matched ? '<span style="color:var(--green)">matches</span>' : '<span style="color:var(--red)">does not match</span>'}.`;
      return `<div class="inline-actions">${text} Confirm or reject in Staff controls · ${s.attempts} attempt${s.attempts === 1 ? '' : 's'} left.</div>`;
    }
    case 'AT_CHANGING_ROOM':
      return '<div class="inline-actions">Patient is changing. The patient taps “I am ready”, or staff press Scan done / ready.</div>';
    case 'TRIP_COMPLETE':
      return '<div class="inline-actions">Face template deleted. Start the next appointment when ready.</div>';
    default:
      return '';
  }
}

function renderPatient(s) {
  if (!s.patient) {
    setHTML($('patientCard'), `<div class="empty"><b style="color:var(--ink)">No active escort</b><br>Start an appointment on the left, or enter a manual patient.</div>`);
    return;
  }
  setHTML($('patientCard'), `
    <div class="patient">
      <div class="patient-top">
        <div class="avatar">${initials(s.patient.name)}</div>
        <div style="flex:1;min-width:0"><h2>${esc(s.patient.name)}</h2><p>${patientLine(s)}</p></div>
        <span class="pill ${s.face_stored ? 'teal' : ''}">${s.face_stored ? 'Face stored' : 'No face stored'}</span>
      </div>
      ${stepper(s)}
      <div class="says"><div class="label">Robot says</div><p>“${esc(s.speech)}”</p></div>
      ${contextBlock(s)}
    </div>`);
}

function renderCameras(s) {
  const tracking = s.state === 'PATIENT_LOST_ALERT' ? ['Lost', 'red'] : s.state === 'REGISTERING' ? ['Registering', 'amber']
    : s.state === 'IDENTIFYING' ? ['Scanning', 'violet']
    : s.tracking && s.state === 'GUIDING_ACTIVE' ? ['Tracking', 'green'] : [Object.keys(s.cameras).length ? 'Standby' : 'No camera', ''];
  pill($('camPill'), ...tracking);
  for (const role of ['front', 'rear']) {
    const cam = s.cameras[role];
    const el = $(`cam-${role}`);
    const remote = cam && cam.index === 'browser';
    const tag = role === 'front' ? `${remote ? 'ROBOT PC' : 'FRONT'} · registration` : `${remote ? 'ROBOT PC' : 'REAR'} · following${s.shared_camera ? ' (same camera)' : ''}`;
    const shell = cam
      ? `<img src="/stream/${role}.mjpg" alt="${role} camera"><span class="tag">${tag}</span><span class="meta" data-meta></span>`
      : `<div class="offline">No camera connected<br><span style="font-size:12px">start with --front-camera N</span></div><span class="tag">${tag}</span>`;
    setHTML(el, shell);
    const meta = el.querySelector('[data-meta]');
    if (meta) meta.textContent = cam.error ? cam.error : `${cam.resolution || '…'} · ${cam.fps} fps`;
  }
}

function renderMetrics(s) {
  const v = s.vision;
  const tracking = s.tracking && ['GUIDING_ACTIVE', 'PATIENT_LOST_ALERT'].includes(s.state);
  const sim = tracking && v.similarity != null ? v.similarity : null;
  const pct = x => `${Math.max(0, Math.min(1, x)) * 100}%`;
  const dist = { FAR: .2, OK: .55, CLOSE: .9 }[v.distance];
  const pos = { LEFT: .15, CENTER: .5, RIGHT: .85 }[v.position];
  setHTML($('metrics'), `
    <div class="metric"><span class="label">Identity match</span>
      <div class="value">${sim == null ? '—' : sim.toFixed(2)} <small>/ ${v.threshold.toFixed(2)}</small></div>
      <div class="meter"><i class="${sim != null && sim < v.threshold ? 'warn' : ''}" style="width:${pct(sim || 0)}"></i><b style="left:${pct(v.threshold)}"></b></div></div>
    <div class="metric"><span class="label">Distance</span>
      <div class="value">${tracking && v.distance ? esc(v.distance) : '—'}</div>
      <div class="meter"><i style="width:${pct(tracking && dist || 0)}"></i><b style="left:55%"></b></div></div>
    <div class="metric"><span class="label">Position</span>
      <div class="value">${tracking && v.position ? esc(v.position) : '—'}</div>
      <div class="meter"><i style="width:${pct(tracking && pos || 0)}"></i><b style="left:50%"></b></div></div>`);
  const view = !tracking ? ['— in view', ''] : v.in_view ? ['In view', 'green'] : ['Not in view', 'red'];
  $('viewPill').textContent = view[0];
  $('viewPill').className = `pill ${view[1]}`;
}

function renderControls(s) {
  const at = s.state;
  const guiding = ['GUIDING_ACTIVE', 'PATIENT_LOST_ALERT'].includes(at);
  const readyLabel = at === 'AT_CHANGING_ROOM' ? 'Patient ready' : 'Scan done / ready';
  setHTML($('controls'), `
    <div class="two">
      ${btn('Confirm identity', 'decide', { disabled: at !== 'CONFIRM_IDENTITY', data: { accepted: 1 } })}
      ${btn('Reject identity', 'decide', { disabled: at !== 'CONFIRM_IDENTITY', data: { accepted: 0 } })}
      ${btn(readyLabel, 'ready', { disabled: !['AT_CHANGING_ROOM', 'AT_CT_ROOM'].includes(at) })}
      ${s.help ? btn('Resolve help', 'clear_help', { cls: 'danger' }) : btn('Raise help', 'help', { cls: 'danger', disabled: !s.patient, data: { source: 'staff' } })}
    </div>
    <label class="inline-actions" style="justify-content:space-between;cursor:pointer">
      <span>Auto-confirm when the face matches</span>
      <input type="checkbox" data-toggle="auto_confirm" ${s.auto_confirm ? 'checked' : ''} style="width:18px;height:18px;accent-color:var(--teal)">
    </label>
    <span class="label">Robot arrived at (simulate)</span>
    <div class="chips">${s.route.map((place, i) => btn(esc(place), 'arrived', {
      cls: 'small', data: { location: place },
      disabled: !s.patient || (i === 0 ? false : !(guiding && s.next_stop === place)),
    })).join('')}</div>
    ${btn('Delete all faces', 'delete_faces', { cls: 'block', disabled: !s.vision.faces_stored && !s.face_stored })}
    ${btn('End trip &amp; reset', 'end', { cls: 'danger block', disabled: !s.patient })}`);
}

function renderEdge(s) {
  const v = s.vision;
  const cams = Object.entries(s.cameras);
  const camText = !cams.length ? 'none' : s.shared_camera ? `1 shared · ${cams[0][1].fps} fps` : cams.map(([r, c]) => `${r} ${c.fps}`).join(' · ') + ' fps';
  setHTML($('edge'), `
    <div><span>Faces stored</span><b>${v.faces_stored} / ${v.faces_capacity}</b></div>
    <div><span>Memory (peak)</span><b>${v.memory_mb}${v.memory_total_mb ? ' / ' + v.memory_total_mb : ''} MB</b></div>
    <div><span>Inference</span><b>${v.inference_ms} ms (max ${v.inference_max_ms})</b></div>
    <div><span>Slow cycles (&gt;250 ms)</span><b>${v.slow_cycles}</b></div>
    <div><span>Cameras</span><b>${esc(camText)}</b></div>
    <div><span>Robot base</span><b>simulated</b></div>
    <div><span>ACU gateway</span><b>simulated</b></div>`);
}

function renderLog(s) {
  setHTML($('log'), s.log.map(e => `
    <div class="log-row"><span class="t">${e.t.toFixed(1)}s</span><span class="k ${e.kind}">${e.kind}</span><span class="x">${esc(e.text)}</span></div>`).join('')
    || '<div class="empty">No activity yet</div>');
}

// Repeating two-tone alarm until acknowledged. Browsers allow audio after the first click on the page.
let audio = null, alarmTimer = null;
function beep() {
  try {
    audio = audio || new (window.AudioContext || window.webkitAudioContext)();
    [0, .25].forEach((delay, i) => {
      const o = audio.createOscillator(), g = audio.createGain();
      o.frequency.value = i ? 660 : 880;
      g.gain.setValueAtTime(.0001, audio.currentTime + delay);
      g.gain.exponentialRampToValueAtTime(.25, audio.currentTime + delay + .02);
      g.gain.exponentialRampToValueAtTime(.0001, audio.currentTime + delay + .22);
      o.connect(g).connect(audio.destination);
      o.start(audio.currentTime + delay); o.stop(audio.currentTime + delay + .24);
    });
  } catch (e) { /* audio unavailable */ }
}
function renderAlarm(s) {
  const a = s.alarm, ringing = a && !a.acknowledged;
  if (ringing && !alarmTimer) { beep(); alarmTimer = setInterval(beep, 2000); }
  if (!ringing && alarmTimer) { clearInterval(alarmTimer); alarmTimer = null; }
  document.title = ringing ? (Math.floor(Date.now() / 1000) % 2 ? '⚠ PATIENT MISSING' : 'Companion Console') : 'Companion Console';
  if (!ringing) { setHTML($('alarm'), ''); return; }
  setHTML($('alarm'), `
    <div class="alarm-backdrop"><div class="alarm" role="alertdialog" aria-labelledby="alarmTitle">
      <div class="ring"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 3l9.5 17h-19z"/><path d="M12 10v4M12 17v.5"/></svg></div>
      <h2 id="alarmTitle">${esc(a.name)} is missing</h2>
      <div class="timer" data-timer></div>
      <p>${esc(a.patient_id)} has not been seen by the robot camera${a.heading ? ` on the way to <b>${esc(a.heading)}</b>` : ''}.
        The robot has stopped and is calling the patient.</p>
      <div class="actions">
        ${btn('Acknowledge', 'acknowledge', { cls: 'primary' })}
        ${btn('Send staff (raise help)', 'help', { data: { source: 'staff' }, disabled: !!s.help })}
      </div>
    </div></div>`);
  const t = $('alarm').querySelector('[data-timer]');
  if (t) t.textContent = `not seen for ${Math.floor(s.lost_for || 0)} s`;
}

function renderBanner(s) {
  let html = '';
  if (s.help) html = `<div class="banner red"><span>Help requested by ${esc(s.help.source)} — ${esc(s.help.reason)}</span>${btn('Resolve', 'clear_help', { cls: 'small danger' })}</div>`;
  else if (s.banner) {
    const timer = s.state === 'PATIENT_LOST_ALERT' && s.lost_for != null
      ? `<span class="pill ${s.alarm ? 'red' : 'amber'}" data-lost></span>` : '';
    html = `<div class="banner ${s.alarm ? 'red' : ''}"><span>${esc(s.banner)}</span>${timer}</div>`;
  }
  setHTML($('banner'), html);
  const lost = $('banner').querySelector('[data-lost]');
  if (lost) lost.textContent = s.alarm ? `missing ${Math.floor(s.lost_for)} s` : `lost ${Math.floor(s.lost_for)} s · alert at ${s.alert_after} s`;
}

function render(s, online) {
  pill($('livePill'), online ? 'Live' : 'Offline', online ? 'green' : 'red');
  if (!s) return;
  pill($('statePill'), ...STATE_PILL[s.state] || [s.state, '']);
  renderBanner(s); renderAlarm(s); renderAppointments(s); renderPatient(s); renderCameras(s);
  renderMetrics(s); renderControls(s); renderEdge(s); renderLog(s);
}

document.addEventListener('click', async e => {
  if (!audio) { try { audio = new (window.AudioContext || window.webkitAudioContext)(); } catch (err) { /* no audio */ } }
  const b = e.target.closest('[data-act]');
  if (!b || b.disabled) return;
  const d = b.dataset;
  if (d.act === 'end' && !confirm('End this trip and delete the patient’s face?')) return;
  if (d.act === 'delete_faces' && !confirm('Delete all stored faces? Tracking will stop.')) return;
  const extra = {};
  if (d.appt) extra.appointment_id = d.appt;
  if (d.accepted !== undefined) extra.accepted = d.accepted === '1';
  if (d.location) extra.location = d.location;
  if (d.source) extra.source = d.source;
  const s = await act(d.act, extra);
  if (s) render(s, true);
});

document.addEventListener('change', async e => {
  if (e.target.dataset.toggle !== 'auto_confirm') return;
  const s = await act('auto_confirm', { enabled: e.target.checked });
  if (s) render(s, true);
});

$('manual').addEventListener('submit', async e => {
  e.preventDefault();
  const s = await act('start', { patient_id: $('mId').value, name: $('mName').value });
  if (s) { $('mId').value = ''; $('mName').value = ''; render(s, true); }
});

poll(render);
