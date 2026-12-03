"""Loopback-only ACU adapter: explicit recognition, expiring candidates, operator confirmation."""
import argparse
import base64
import binascii
import csv
import hmac
import json
import secrets
import ssl
import hashlib
import ipaddress
import subprocess
import time
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from uuid import uuid4
import cv2
import numpy as np
from src.utils.file_manager import ROOT
from src.data_collection.generate_patients import consented
from src.camera.camera_manager import CameraManager
from src.camera.preview import show
from src.recognition.engine import Engine, match


class ApiError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


class LatestFrame:
    """Keep only one recent frame in memory; reject stale/disconnected input."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.frame = None
        self.updated = 0

    def update(self, frame):
        with self.lock:
            self.frame = frame.copy() if frame is not None else None
            self.updated = self.clock()

    def snapshot(self):
        with self.lock:
            if self.frame is None or self.clock() - self.updated > .5:
                raise RuntimeError('No fresh camera frame')
            return self.frame.copy()


class RecognitionBackend:
    """Models stay loaded. Explicit requests use the latest consented preview frame."""
    def __init__(self, camera_index=0, gallery=None):
        galleries = sorted((ROOT / 'data/recognition').glob('*/gallery.npz'))
        path = Path(gallery) if gallery else (galleries[-1] if galleries else None)
        if path is None:
            raise ValueError('No gallery: run python -m src.recognition.evaluate')
        with np.load(path, allow_pickle=False) as data:
            self.ids = data['identities'].copy()
            self.templates = data['templates'].copy()
            self.threshold, self.margin = float(data['threshold']), float(data['margin'])
        if not 1 <= len(self.ids) <= 5 or len(set(self.ids)) != len(self.ids):
            raise ValueError('Gallery must contain 1–5 distinct identities')
        if self.templates.ndim != 2 or self.templates.shape[0] != len(self.ids) or not np.isfinite(self.templates).all():
            raise ValueError('Invalid gallery templates')
        if not np.allclose(np.linalg.norm(self.templates, axis=1), 1, atol=1e-4):
            raise ValueError('Gallery templates must be normalized')
        if not -1 <= self.threshold <= 1 or not 0 <= self.margin <= 2:
            raise ValueError('Invalid gallery thresholds')
        with (ROOT / 'data/patients.csv').open(newline='') as f:
            self.patients = {r['patient_id']: r for r in csv.DictReader(f)}
        self.engine = Engine()
        self.camera_index = camera_index
        self.gallery_id = path.parent.name
        self.frames = LatestFrame()

    def eligible(self, patient):
        row = self.patients.get(patient, {})
        return (row.get('biometric_consent') == 'True' and row.get('registration_status') == 'Registered'
                and consented(ROOT, patient))

    def from_frame(self, frame):
        if not all(self.eligible(str(p)) for p in self.ids):
            raise RuntimeError('Gallery includes a missing/unconsented registration; rebuild it')
        feature, _ = self.engine.extract(frame)
        result = match(feature, self.ids, self.templates, self.threshold, self.margin)
        patient = result['prediction']
        if patient == 'unknown':
            return dict(status='unknown', reason='weak_or_ambiguous_match')
        return dict(status='candidate', patient_id=patient,
                    patient_alias=self.patients[patient]['patient_alias'],
                    similarity=round(result['score'], 5), margin=round(result['margin'], 5))

    def __call__(self):
        try:
            frame = self.frames.snapshot()
        except RuntimeError:
            return dict(status='error', reason='camera_feed_unavailable_or_stale')
        try:
            return self.from_frame(frame)
        except ValueError:
            return dict(status='unknown', reason='single_detectable_face_required')


class Sessions:
    def __init__(self, recognize, eligible=lambda patient: True, clock=time.monotonic, ttl=120, candidate_ttl=30):
        self.recognize, self.eligible, self.clock = recognize, eligible, clock
        self.ttl, self.candidate_ttl = ttl, candidate_ttl
        self.items = {}

    def create(self, consent):
        if consent is not True:
            raise ApiError(400, 'consent_confirmed must be true for the current volunteer')
        now = self.clock()
        self.items = {k: v for k, v in self.items.items() if v['expires'] > now}
        if len(self.items) >= 100:
            raise ApiError(429, 'Too many active sessions')
        sid = uuid4().hex
        self.items[sid] = dict(status='pending', attempts=0, expires=now+self.ttl, request_id=None)
        return dict(session_id=sid, expires_in_seconds=self.ttl, status='pending', attempts_remaining=3)

    def get(self, sid):
        state = self.items.get(sid)
        if state is None:
            raise ApiError(404, 'Unknown session')
        if self.clock() >= state['expires']:
            del self.items[sid]
            raise ApiError(410, 'Session expired; create a new session')
        return state

    def attempt(self, sid, recognize=None):
        state = self.get(sid)
        if state['status'] in ('confirmed', 'blocked'):
            raise ApiError(409, 'Session is complete or blocked; staff assistance required')
        if state['status'] == 'candidate' and self.clock() < state['candidate_expires']:
            raise ApiError(409, 'Confirm or reject the current candidate first')
        if state['attempts'] >= 3:
            state['status'] = 'blocked'
            raise ApiError(409, 'Attempt limit reached; staff assistance required')
        state['attempts'] += 1
        state.pop('candidate', None)
        state['request_id'] = uuid4().hex
        started = self.clock()
        try:
            result = (recognize or self.recognize)()
        except Exception:
            result = dict(status='error', reason='recognition_unavailable')
        elapsed = self.clock() - started
        if self.clock() >= state['expires'] or elapsed > 3:
            result = dict(status='error', reason='recognition_deadline_exceeded')
        if result.get('status') == 'candidate' and self.eligible(result['patient_id']):
            state['candidate'] = result
            state['candidate_expires'] = min(state['expires'], self.clock()+self.candidate_ttl)
            state['status'] = 'candidate'
        else:
            if result.get('status') == 'candidate':
                result = dict(status='error', reason='consent_or_registration_unavailable')
            state['status'] = 'blocked' if state['attempts'] >= 3 else result['status']
        return dict(result, status=state['status'], session_id=sid, request_id=state['request_id'],
                    attempts_remaining=3-state['attempts'], confirmation_required=state['status']=='candidate',
                    candidate_expires_in_seconds=max(0, state.get('candidate_expires', 0)-self.clock()) if state['status']=='candidate' else 0,
                    elapsed_ms=round(elapsed*1000), identity_confirmed=False)

    def decide(self, sid, request_id, accepted):
        state = self.get(sid)
        if type(accepted) is not bool:
            raise ApiError(400, 'accepted must be a boolean')
        if state['status'] != 'candidate' or request_id != state['request_id']:
            raise ApiError(409, 'No matching candidate; stale or duplicate decision')
        if self.clock() >= state['candidate_expires']:
            state['status'] = 'blocked' if state['attempts'] >= 3 else 'pending'
            state.pop('candidate', None)
            raise ApiError(410, 'Candidate expired; recognition must be repeated')
        candidate = state.pop('candidate')
        if accepted and not self.eligible(candidate['patient_id']):
            state['status'] = 'blocked'
            raise ApiError(409, 'Consent or registration is no longer available')
        state['status'] = 'confirmed' if accepted else ('blocked' if state['attempts'] >= 3 else 'pending')
        response = dict(session_id=sid, request_id=request_id, status=state['status'], identity_confirmed=accepted,
                        attempts_remaining=3-state['attempts'], clinical_scan_authorized=False)
        if accepted:
            response.update(patient_id=candidate['patient_id'], patient_alias=candidate['patient_alias'])
        return response


def decode_robot_jpeg(encoded):
    """Limit both compressed bytes and dimensions before OpenCV allocates pixels."""
    if not isinstance(encoded, str) or len(encoded) > 2800000:
        raise ApiError(400, 'jpeg_base64 must be a size-limited string')
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise ApiError(400, 'Invalid base64 JPEG')
    if len(raw) > 2 * 1024 * 1024 or not raw.startswith(b'\xff\xd8'):
        raise ApiError(400, 'Expected a JPEG no larger than 2 MiB')
    position, dimensions = 2, None
    while position < len(raw):
        if raw[position] != 255:
            break
        while position < len(raw) and raw[position] == 255:
            position += 1
        if position >= len(raw):
            break
        marker = raw[position]; position += 1
        if marker in (0xDA, 0xD9):
            break
        if position + 2 > len(raw):
            break
        length = int.from_bytes(raw[position:position+2], 'big')
        if length < 2 or position + length > len(raw):
            break
        if marker in (0xC0, 0xC1, 0xC2) and length >= 8:
            h = int.from_bytes(raw[position+3:position+5], 'big')
            w = int.from_bytes(raw[position+5:position+7], 'big')
            dimensions = (h, w)
            break
        position += length
    if dimensions is None or not all(0 < n <= 4096 for n in dimensions) or dimensions[0]*dimensions[1] > 4000000:
        raise ApiError(400, 'Unsupported JPEG dimensions (maximum 4 megapixels)')
    frame = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if frame is None or frame.shape[:2] != dimensions:
        raise ApiError(400, 'JPEG decode failed')
    return frame


def handler_for(sessions, token, image_recognize=None, gateway_camera=False):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Never log identifiers, tokens, or biometric results.

        def reply(self, status, body):
            encoded = json.dumps(body, allow_nan=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Length', str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def access(self):
            if self.headers.get('Origin') is not None:
                raise ApiError(403, 'Browser requests are disabled; use the local gateway adapter')
            expected_host = f'{self.server.server_address[0]}:{self.server.server_port}'
            if self.headers.get('Host') != expected_host:
                raise ApiError(403, 'Use the exact loopback host and port')
            if not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer '+token):
                raise ApiError(401, 'Bearer token required')

        def dispatch(self):
            self.access()
            if self.command == 'GET' and self.path == '/health':
                return dict(status='ok', api_version='2', scope='local_identity_demo', camera_tested=False, robot_frame_input=image_recognize is not None, gateway_camera=gateway_camera)
            if self.command != 'POST':
                raise ApiError(404, 'Route not found')
            if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                raise ApiError(415, 'Use application/json')
            try:
                size = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                raise ApiError(400, 'Invalid Content-Length')
            limit = 3 * 1024 * 1024 if image_recognize and self.path.endswith('/recognize-frame') else 4096
            if not 0 < size <= limit or self.headers.get('Transfer-Encoding'):
                raise ApiError(413, 'JSON body exceeds endpoint limit')
            try:
                body = json.loads(self.rfile.read(size))
            except (ValueError, UnicodeError):
                raise ApiError(400, 'Invalid JSON')
            if not isinstance(body, dict):
                raise ApiError(400, 'JSON object required')
            if self.path == '/v1/sessions':
                return sessions.create(body.get('consent_confirmed'))
            parts = self.path.strip('/').split('/')
            if len(parts) != 4 or parts[:2] != ['v1', 'sessions']:
                raise ApiError(404, 'Route not found')
            if parts[3] == 'recognize-frame' and image_recognize is not None:
                sessions.get(parts[2])
                frame = decode_robot_jpeg(body.get('jpeg_base64'))
                return sessions.attempt(parts[2], lambda: image_recognize(frame))
            if parts[3] == 'recognize':
                return sessions.attempt(parts[2])
            if parts[3] == 'decision':
                return sessions.decide(parts[2], body.get('request_id'), body.get('accepted'))
            raise ApiError(404, 'Route not found')

        def do_GET(self):
            self.connection.settimeout(5)
            try:
                self.reply(200, self.dispatch())
            except ApiError as exc:
                self.reply(exc.status, dict(error=exc.message, identity_confirmed=False))
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass
            except Exception:
                self.reply(500, dict(error='Internal service error', identity_confirmed=False))

        do_POST = do_GET
    return Handler


def private_lan(host):
    try:
        address = ipaddress.IPv4Address(host)
        return any(address in ipaddress.IPv4Network(net) for net in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
    except ipaddress.AddressValueError:
        return False


def local_tls(folder):
    """Generate a local self-signed identity; Android pins its exact certificate."""
    certificate, key = folder / 'server-cert.pem', folder / 'server-key.pem'
    if not certificate.exists() and not key.exists():
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                        '-keyout', str(key), '-out', str(certificate), '-days', '30',
                        '-subj', '/CN=Patient Companion Local Demo'], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    key.chmod(0o600)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(certificate), str(key))
    der = ssl.PEM_cert_to_DER_cert(certificate.read_text())
    return context, hashlib.sha256(der).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--port', type=int, default=8765)
    p.add_argument('--lan-host', help='Opt-in private IPv4 of this Mac; enables pinned HTTPS for the Android demo')
    p.add_argument('--camera-index', type=int, help='Mac camera index; required unless --robot-camera or --gateway-url')
    p.add_argument('--robot-camera', action='store_true', help='Accept explicit robot JPEG captures; do not open any Mac camera')
    p.add_argument('--gateway-url', help='Organizer gateway base URL; read JPEGs instead of opening a camera')
    p.add_argument('--robot-id', help='Assigned gateway robot identifier')
    p.add_argument('--gallery', type=Path)
    args = p.parse_args()
    if args.camera_index is None and not (args.robot_camera or args.gateway_url):
        p.error('--camera-index is required when using the Mac camera (find it with python -m src.camera.camera_test --list)')
    if not 1024 <= args.port <= 65535 or (args.camera_index is not None and args.camera_index < 0):
        p.error('Use port 1024–65535 and a nonnegative camera index')
    if args.gateway_url and (args.robot_camera or not args.robot_id):
        p.error('--gateway-url requires --robot-id and cannot combine with --robot-camera')
    host = args.lan_host or '127.0.0.1'
    if args.lan_host and not private_lan(host):
        p.error('--lan-host must be a private IPv4 address of this Mac (10.x, 172.16–31.x, or 192.168.x)')
    folder = ROOT / 'data/integration'
    folder.mkdir(parents=True, exist_ok=True)
    token_path = folder / 'service.token'
    if not token_path.exists():
        with token_path.open('x') as f:
            token_path.chmod(0o600)
            f.write(secrets.token_urlsafe(32))
    token_path.chmod(0o600)
    token = token_path.read_text().strip()
    if len(token) < 32:
        p.exit(1, 'Invalid token file; remove it to generate a fresh token.\n')
    backend = RecognitionBackend(args.camera_index, args.gallery)
    if args.gateway_url:
        from src.integration.gateway_camera import GatewayCamera
        backend.frames = GatewayCamera(args.gateway_url, args.robot_id)
    print('Gateway camera: publisher must be active; consent is confirmed in the client.' if args.gateway_url else 'Robot camera input: consent is confirmed on the robot.' if args.robot_camera else 'Close other camera apps. Live preview saves nothing; keep only consenting volunteers in view.')
    if not (args.robot_camera or args.gateway_url) and input('Confirm everyone in view consents to the preview; type YES: ') != 'YES':
        print('Camera not opened.')
        return
    camera = CameraManager(args.camera_index)
    worker = None
    def recognize_image(frame):
        try:
            return backend.from_frame(frame)
        except ValueError:
            return dict(status='unknown', reason='single_detectable_face_required')
    with HTTPServer((host, args.port), handler_for(Sessions(backend, backend.eligible), token, recognize_image if args.robot_camera else None, gateway_camera=bool(args.gateway_url))) as server:
        scheme = 'http'
        if args.lan_host:
            context, fingerprint = local_tls(folder)
            server.socket = context.wrap_socket(server.socket, server_side=True)
            pairing = folder / 'android-pairing.json'
            with pairing.open('w') as out:
                pairing.chmod(0o600)
                json.dump(dict(server_url=f'https://{host}:{args.port}', certificate_sha256=fingerprint, token=token), out, indent=2)
            print(f'Android pairing details (keep private): {pairing}', flush=True)
            scheme = 'https'
        try:
            if args.robot_camera or args.gateway_url:
                print(f'Ready for robot captures: {scheme}://{host}:{args.port} (no Mac camera opened)', flush=True)
                server.serve_forever()
                return
            if not camera.open(1920, 1200):
                raise RuntimeError('Camera unavailable')
            print('Starting camera preview...', flush=True)
            while True:
                frame = camera.read()
                if frame is None:
                    backend.frames.update(None)
                    raise RuntimeError('Camera disconnected')
                backend.frames.update(frame)
                h, w = frame.shape[:2]
                key = show(frame, f'{w}x{h} | ACU live preview | Q stops service\nUse Terminal 2 client to recognize and confirm. No images saved.', 'ACU recognition camera')
                if worker is None:
                    worker = threading.Thread(target=server.serve_forever, daemon=True)
                    worker.start()
                    print(f'Camera ready. Local service: {scheme}://{host}:{args.port}', flush=True)
                if key in (ord('q'), ord('Q')):
                    break
        except KeyboardInterrupt:
            pass
        except (RuntimeError, OSError, cv2.error) as exc:
            print('Service stopped:', exc)
        finally:
            if not args.gateway_url:
                backend.frames.update(None)
            if worker is not None:
                server.shutdown()
                worker.join(timeout=5)
            camera.release()
            cv2.destroyAllWindows()

if __name__ == '__main__':
    main()
