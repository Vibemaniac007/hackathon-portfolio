"""Companion Console: staff dashboard + patient screen for the CT escort demo.

    python -m src.console.server --front-camera 0 [--rear-camera 1] [--lan-host <Mac IP>]

Staff console: http://127.0.0.1:8780/   Patient screen: http://127.0.0.1:8780/patient
Loopback by default. --lan-host serves HTTPS on the Mac's private address so another device on the
same Wi-Fi can open both pages (access key printed at start-up). Without --front-camera the patient
screen's own camera ("Use this camera") supplies the frames for identification and tracking. Frames, face templates and the activity log stay in RAM.
Robot motion and ACU messages are simulated and labelled as such.
"""
import argparse
import csv
import hmac
import json
import platform
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from src.utils.file_manager import ROOT
from src.console.state import Escort
from src.console.vision import Vision, CameraWorker, RemoteCamera
from src.integration.service import local_tls

STATIC = Path(__file__).resolve().parent / 'static'
TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css', '.js': 'application/javascript', '.svg': 'image/svg+xml'}
PAGES = {'/': 'console.html', '/patient': 'patient.html'}


def rows(name):
    path = ROOT / 'data' / name
    if not path.exists():
        return []
    with path.open(newline='') as f:
        return list(csv.DictReader(f))


def load_gallery():
    import numpy as np
    runs = sorted((ROOT / 'data/recognition').glob('*/gallery.npz'))
    if not runs:
        return None
    with np.load(runs[-1], allow_pickle=False) as g:
        return [str(i) for i in g['identities']], g['templates'], float(g['threshold']), float(g['margin'])


class Console:
    def __init__(self, args):
        self.lock = threading.RLock()
        self.escort = Escort(rows('patients.csv'), rows('appointments.csv'), rows('ct_rooms.csv'), alert_after=args.alert_after)
        self.lost_after = args.lost_after
        self.vision = Vision(self.escort, self.lock, load_gallery(), args.lost_after)
        self.workers, self.remote = {}, None
        if args.front_camera is None:
            self.remote = RemoteCamera(self.vision)
            self.workers = {'front': self.remote, 'rear': self.remote}
        else:
            same = args.rear_camera is None or args.rear_camera == args.front_camera
            front = CameraWorker(args.front_camera, ['front', 'rear'] if same else ['front'], self.vision, args.backend)
            self.workers['front'] = front
            self.workers['rear'] = front if same else CameraWorker(args.rear_camera, ['rear'], self.vision, args.backend)
            for worker in set(self.workers.values()):
                worker.start()

    def watch(self):
        """Twice a second: treat a stopped camera feed as a lost patient, escalate long losses to staff."""
        while True:
            time.sleep(.5)
            with self.lock:
                e, last = self.escort, self.vision.last_frame
                if (e.state == 'GUIDING_ACTIVE' and e.tracking
                        and (last is None or time.monotonic() - last > self.lost_after + 1)):
                    e.lost('camera_feed_stopped')
                fired = e.tick()
                alarm = dict(e.alarm) if fired else None
            if alarm:
                notify_mac(alarm, e.alert_after)

    @property
    def threads(self):
        return [w for w in set(self.workers.values()) if isinstance(w, CameraWorker)]

    def state(self):
        with self.lock:
            snap = self.escort.snapshot()
            snap['vision'] = self.vision.metrics()
        snap['cameras'] = {role: w.status() for role, w in self.workers.items()}
        snap['shared_camera'] = len(set(self.workers.values())) == 1 and bool(self.workers)
        snap['clock'] = time.strftime('%H:%M')
        return snap

    def act(self, body):
        action, e, v = body.get('action'), self.escort, self.vision
        with self.lock:
            if action == 'start':
                e.start(body.get('appointment_id'), body.get('patient_id'), body.get('name'))
            elif action == 'consent':
                e.consent(bool(body.get('accepted')))
            elif action == 'decide':
                pid = e.patient and e.patient['patient_id']
                e.decide(bool(body.get('accepted')))
                if not body.get('accepted'):
                    v.forget(pid)
            elif action == 'arrived':
                e.arrived(str(body.get('location', '')))
            elif action == 'ready':
                e.ready()
                if e.state == 'TRIP_COMPLETE':
                    v.delete_faces()
            elif action == 'help':
                if body.get('source') == 'patient':
                    e.raise_help('patient', 'patient pressed "I need help" on the patient screen')
                else:
                    e.raise_help('staff', 'raised from the staff console')
            elif action == 'auto_confirm':
                e.auto_confirm = bool(body.get('enabled'))
                e._event('EVENT', f'auto_confirm {"on" if e.auto_confirm else "off"} (staff)')
            elif action == 'acknowledge':
                e.acknowledge()
            elif action == 'clear_help':
                e.clear_help()
            elif action == 'delete_faces':
                v.delete_faces()
                e.faces_deleted()
            elif action == 'end':
                if e.patient:
                    v.forget(e.patient['patient_id'])
                e.end()
            else:
                raise ValueError('Unknown action')


def notify_mac(alarm, seconds):
    """macOS notification with sound on the console Mac, even when no browser is open."""
    if platform.system() != 'Darwin':
        return
    text = f'{alarm["name"]} ({alarm["patient_id"]}) not seen for {seconds:.0f}s'
    if alarm['heading']:
        text += f' - was heading to {alarm["heading"]}'
    script = (f'display notification {json.dumps(text)} with title "Patient missing" '
              f'subtitle "Companion Console" sound name "Sosumi"')
    try:
        subprocess.Popen(['osascript', '-e', script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def handler(console, key):
    class Handler(BaseHTTPRequestHandler):
        server_version = 'CompanionConsole'

        def log_message(self, *args):
            pass  # no request logging: URLs can carry patient actions

        def _allowed(self, query):
            if self.client_address[0] in ('127.0.0.1', '::1'):
                return True
            supplied = query.get('key', [''])[0] or self._cookie()
            return bool(key) and hmac.compare_digest(supplied, key)

        def _cookie(self):
            for part in self.headers.get('Cookie', '').split(';'):
                name, _, value = part.strip().partition('=')
                if name == 'console_key':
                    return value
            return ''

        def _send(self, status, body, ctype='application/json', extra=()):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            for header in extra:
                self.send_header(*header)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if not self._allowed(query):
                return self._send(403, b'Access key required', 'text/plain')
            extra = [('Set-Cookie', f'console_key={key}; HttpOnly; Secure; SameSite=Strict; Path=/')] if query.get('key') else []
            if url.path in PAGES or url.path.startswith('/static/'):
                name = PAGES.get(url.path) or url.path[len('/static/'):]
                path = (STATIC / name).resolve()
                if STATIC not in path.parents or not path.is_file():
                    return self._send(404, b'Not found', 'text/plain')
                return self._send(200, path.read_bytes(), TYPES.get(path.suffix, 'application/octet-stream'), extra)
            if url.path == '/api/state':
                return self._send(200, console.state())
            if url.path in ('/stream/front.mjpg', '/stream/rear.mjpg'):
                return self._stream(console.workers.get(url.path.split('/')[-1].split('.')[0]))
            self._send(404, b'Not found', 'text/plain')

        def do_POST(self):
            path = urlparse(self.path).path
            if path not in ('/api/action', '/api/frame'):
                return self._send(404, {'error': 'Not found'})
            if not self._allowed({}):
                return self._send(403, {'error': 'Access key required'})
            if path == '/api/frame':
                return self._frame()
            try:
                length = int(self.headers.get('Content-Length', 0))
                if length > 4096:
                    raise ValueError('Request too large')
                console.act(json.loads(self.rfile.read(length) or b'{}'))
            except (ValueError, json.JSONDecodeError) as exc:
                return self._send(400, {'error': str(exc)})
            self._send(200, console.state())

        def _frame(self):
            if console.remote is None:
                return self._send(409, {'error': 'Console uses a local camera (--front-camera)'})
            try:
                length = int(self.headers.get('Content-Length', 0))
                if length > RemoteCamera.MAX_BYTES:
                    raise ValueError('Frame too large')
                result = console.remote.submit(self.rfile.read(length))
            except ValueError as exc:
                return self._send(400, {'error': str(exc)})
            result['state'] = console.escort.state
            self._send(200, result)

        def _stream(self, worker):
            if worker is None:
                return self._send(404, b'No camera', 'text/plain')
            self.send_response(200)
            self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=frame')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            last = -1
            try:
                while True:
                    if worker.frame_id != last and worker.jpeg:
                        last, jpeg = worker.frame_id, worker.jpeg
                        self.wfile.write(b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: '
                                         + str(len(jpeg)).encode() + b'\r\n\r\n' + jpeg + b'\r\n')
                    time.sleep(.06)
            except (BrokenPipeError, ConnectionResetError):
                pass
    return Handler


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--front-camera', type=int, help='Camera index used to register the patient at reception')
    p.add_argument('--rear-camera', type=int, help='Camera index used while following (default: same as front)')
    p.add_argument('--backend', choices=['auto', 'avfoundation', 'default'], default='auto')
    p.add_argument('--port', type=int, default=8780)
    p.add_argument('--lan-host', help='Private IPv4 of this Mac so the robot tablet can open the patient screen')
    p.add_argument('--lost-after', type=float, default=2.0, help='Seconds without the patient before PATIENT LOST')
    p.add_argument('--alert-after', type=float, default=10.0, help='Seconds lost before the staff "patient missing" alarm')
    args = p.parse_args()
    key = None
    if args.lan_host:
        path = ROOT / 'data/integration/console.token'
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text(secrets.token_urlsafe(24))
        path.chmod(0o600)
        key = path.read_text().strip()
    console = Console(args)
    threading.Thread(target=console.watch, daemon=True).start()
    host = args.lan_host or '127.0.0.1'
    with ThreadingHTTPServer((host, args.port), handler(console, key)) as server:
        server.daemon_threads = True
        scheme = 'http'
        if args.lan_host:  # browsers only allow camera access on HTTPS pages
            context, _ = local_tls(ROOT / 'data/integration')
            server.socket = context.wrap_socket(server.socket, server_side=True)
            scheme = 'https'
        print('Consenting team volunteers only. Frames and face templates stay in RAM; robot motion is simulated.')
        if console.remote:
            print('Camera: the patient screen\'s own camera (press "Use this camera" there).')
        print(f'Staff console:  {scheme}://{host}:{args.port}/' + (f'?key={key}' if key else ''))
        print(f'Patient screen: {scheme}://{host}:{args.port}/patient' + (f'?key={key}' if key else ''))
        if args.lan_host:
            print('Self-signed certificate: on first visit choose "Advanced" -> "Proceed".')
        print('Ctrl+C stops the console.', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            for worker in console.threads:
                worker.running = False


if __name__ == '__main__':
    main()
