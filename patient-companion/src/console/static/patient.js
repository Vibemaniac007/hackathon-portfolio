// Patient screen: one calm card per escort state. Speech is read aloud only after the patient enables voice.
const ICONS = {
  camera: '<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/>',
  face: '<circle cx="12" cy="12" r="9"/><path d="M9 10h.01M15 10h.01M8.5 15c1 1.2 2.2 1.8 3.5 1.8s2.5-.6 3.5-1.8"/>',
  check: '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.7 2.7L16 10"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  wait: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  door: '<path d="M6 21V4h12v17M4 21h16M14 12h.01"/>',
  scan: '<rect x="3" y="8" width="18" height="10" rx="5"/><circle cx="12" cy="13" r="2.5"/>',
  heart: '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M12 7v6M12 16.5v.5"/>',
  lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
};
const icon = (name, cls = '') => `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${ICONS[name]}</svg>`;
const $ = id => document.getElementById(id);
let voice = false, lastSpeech = '', lastView = '';

function view(s) {
  const name = s.patient ? esc(s.patient.name) : '';
  const v = s.vision;
  const card = (ic, title, text, extra = '', tone = '') =>
    `<section class="hero ${tone}"><div class="icon">${ic}</div><div><h1>${title}</h1><p>${text}</p>${extra}</div></section>`;
  if (s.help) return card(icon('help', 'pulse'), 'Help is on the way', 'A member of staff has been called and will be with you shortly.', '', 'red');
  switch (s.state) {
    case 'IDENTIFYING':
      return card(icon('face', 'pulse'), `Hello ${name}`, 'Please look at the camera so I can check it is you.',
        `<div class="progress">${Array.from({ length: v.match_target }, (_, i) => `<span class="${i < v.matching ? 'on' : ''}"></span>`).join('')}</div>
         <div class="note">${icon('lock')}Your face is checked on this robot only.</div>`);
    case 'CONSENT':
      return card(icon('camera'), `Hello ${name}`,
        `I will walk with you to ${esc(s.route[2])}. May I take your photo so I can recognise you on the way?`,
        `<div class="actions"><button class="btn primary" data-consent="1">Yes, take my photo</button><button class="btn" data-consent="0">No, thank you</button></div>
         <div class="note">${icon('lock')}Your photo stays on this robot only and is deleted when your visit ends.</div>`);
    case 'REGISTERING':
      return card(icon('face', 'pulse'), 'Please look at me', 'Stand in front of the robot and hold still for a moment.',
        `<div class="progress">${Array.from({ length: v.register_target }, (_, i) => `<span class="${i < v.registering ? 'on' : ''}"></span>`).join('')}</div>`);
    case 'CONFIRM_IDENTITY':
      return card(icon('check'), 'Thank you', 'A member of staff will confirm your details in a moment.');
    case 'IDENTITY_BLOCKED':
      return card(icon('wait'), 'Please wait here', 'A member of staff is coming to help you.', '', 'amber');
    case 'GUIDING_ACTIVE':
      return card(icon('arrow'), 'Please follow me', `We are going to the <b>${esc(s.next_stop)}</b>. I will walk slowly — take your time.`);
    case 'PATIENT_LOST_ALERT':
      return card(icon('wait', 'pulse'), `${name}, I am waiting for you`,
        s.alarm ? 'Please stay where you are — a member of staff is on the way to help you.'
                : 'Please come back in front of me so we can continue together.', '', 'amber');
    case 'AT_CHANGING_ROOM':
      return card(icon('door'), 'This is the changing room', 'Please change into the gown. Tap the button when you are ready.',
        '<div class="actions"><button class="btn primary" data-ready="1">I am ready</button></div>');
    case 'AT_CT_ROOM':
      return card(icon('scan'), `Welcome to ${esc(s.route[2])}`, 'The CT team will take care of you now. Thank you for walking with me.');
    case 'TRIP_COMPLETE':
      return card(icon('heart'), `Thank you, ${name}`, 'Your photo has been deleted. We wish you all the best.');
    default:
      return card(icon('heart'), 'Welcome', 'A member of staff will start your visit shortly.');
  }
}

function render(s, online) {
  $('status').textContent = online ? 'Connected' : 'Reconnecting…';
  $('status').className = `status ${online ? '' : 'off'}`;
  if (!s) return;
  $('route').innerHTML = stepper(s, { stageNames: false });
  const html = view(s);
  if (html !== lastView) { lastView = html; $('main').innerHTML = html; }
  $('help').disabled = !s.patient || !!s.help;
  if (voice && s.speech && s.speech !== lastSpeech && 'speechSynthesis' in window) {
    speechSynthesis.cancel();
    speechSynthesis.speak(new SpeechSynthesisUtterance(s.speech));
  }
  lastSpeech = s.speech;
}

document.addEventListener('click', async e => {
  const c = e.target.closest('[data-consent]');
  const r = e.target.closest('[data-ready]');
  let s = null;
  if (c) s = await act('consent', { accepted: c.dataset.consent === '1' });
  else if (r) s = await act('ready');
  if (s) render(s, true);
});
$('help').addEventListener('click', async () => { const s = await act('help', { source: 'patient' }); if (s) render(s, true); });
$('voice').addEventListener('click', () => {
  voice = !voice;
  $('voice').textContent = voice ? '🔊 Voice on' : '🔈 Voice off';
  if (voice && lastSpeech && 'speechSynthesis' in window) speechSynthesis.speak(new SpeechSynthesisUtterance(lastSpeech));
});
// ---- this device's camera = the robot camera: post JPEG frames, draw the returned face boxes ----
const cam = { on: false, stream: null, state: 'IDLE' };
const SHOW_SELF = ['IDENTIFYING', 'REGISTERING'];

async function startCamera() {
  if (!window.isSecureContext || !navigator.mediaDevices) {
    toast('Camera needs the https:// link from the Mac console.');
    return;
  }
  try {
    cam.stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false });
  } catch (e) {
    toast('Camera unavailable: ' + (e.message || e.name));
    return;
  }
  const video = $('video');
  video.srcObject = cam.stream;
  await video.play();
  cam.on = true;
  $('camera').textContent = '📷 Camera on';
  loop();
}

function stopCamera() {
  cam.on = false;
  cam.stream?.getTracks().forEach(t => t.stop());
  cam.stream = null;
  $('selfview').hidden = true;
  $('camera').textContent = '📷 Use this camera';
}

async function loop() {
  const video = $('video'), grab = document.createElement('canvas');
  while (cam.on) {
    const started = performance.now();
    const scale = Math.min(1, 1280 / (video.videoWidth || 1280));
    grab.width = Math.round((video.videoWidth || 1280) * scale);
    grab.height = Math.round((video.videoHeight || 720) * scale);
    grab.getContext('2d').drawImage(video, 0, 0, grab.width, grab.height);
    const blob = await new Promise(r => grab.toBlob(r, 'image/jpeg', 0.8));
    try {
      const res = await fetch('/api/frame', { method: 'POST', headers: { 'Content-Type': 'image/jpeg' }, body: blob });
      const out = await res.json();
      if (!res.ok) { toast(out.error || 'Frame rejected'); if (res.status === 409) { stopCamera(); return; } }
      else { cam.state = out.state; drawSelf(grab, out); }
    } catch (e) { /* network blip: keep trying */ }
    // ~6 fps while identifying/following, ~2 fps when idle
    const busy = ['IDENTIFYING', 'REGISTERING', 'GUIDING_ACTIVE', 'PATIENT_LOST_ALERT'].includes(cam.state);
    await new Promise(r => setTimeout(r, Math.max(0, (busy ? 160 : 500) - (performance.now() - started))));
  }
}

function drawSelf(frame, out) {
  const show = SHOW_SELF.includes(out.state);
  $('selfview').hidden = !show;
  if (!show) return;
  const c = $('overlay'), ctx = c.getContext('2d');
  c.width = frame.width; c.height = frame.height;
  ctx.drawImage(frame, 0, 0);
  const sx = frame.width / out.width, sy = frame.height / out.height;
  ctx.lineWidth = Math.max(3, frame.width / 220);
  ctx.font = `600 ${Math.round(frame.width / 32)}px -apple-system, Segoe UI, sans-serif`;
  for (const [x, y, w, h, color, label] of out.boxes) {
    ctx.strokeStyle = ctx.fillStyle = color;
    ctx.strokeRect(x * sx, y * sy, w * sx, h * sy);
    if (label) ctx.fillText(label, x * sx, Math.max(24, y * sy - 10));
  }
}

$('camera').addEventListener('click', () => (cam.on ? stopCamera() : startCamera()));

setInterval(() => { $('clock').textContent = new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }); }, 1000);
$('clock').textContent = new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
poll(render, 500);
