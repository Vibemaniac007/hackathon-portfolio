"""Mimic the robot app with the USB camera: pinned HTTPS to a --robot-camera service, explicit capture, operator confirmation. Saves nothing."""
import argparse
import base64
import hashlib
import http.client
import json
import ssl
import time
from urllib.parse import urlsplit
import cv2
from src.utils.file_manager import ROOT
from src.camera.camera_manager import CameraManager
from src.camera.preview import show

TITLE = 'Robot simulator (USB camera)'


class PinnedClient:
    """Same trust model as the APK: exact certificate fingerprint plus bearer token."""

    def __init__(self, pairing):
        url = urlsplit(pairing['server_url'])
        self.host, self.port = url.hostname, url.port
        self.fingerprint = pairing['certificate_sha256'].lower().replace(':', '')
        self.token = pairing['token']

    def call(self, method, path, body=None):
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE  # replaced by the exact pin below
        conn = http.client.HTTPSConnection(self.host, self.port, context=context, timeout=10)
        try:
            conn.connect()
            if hashlib.sha256(conn.sock.getpeercert(binary_form=True)).hexdigest() != self.fingerprint:
                raise ConnectionError('Server certificate does not match the pairing file')
            conn.request(method, path, None if body is None else json.dumps(body),
                         {'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json'})
            response = conn.getresponse()
            data = json.loads(response.read() or b'{}')
            if response.status >= 400:
                raise ConnectionError(f'HTTP {response.status}: {data.get("error", data)}')
            return data
        finally:
            conn.close()


def robot_jpeg(frame):
    """Match the APK: long edge at most 1280 pixels, quality-90 JPEG."""
    h, w = frame.shape[:2]
    scale = min(1., 1280 / max(h, w))
    ok, buffer = cv2.imencode('.jpg', cv2.resize(frame, (round(w * scale), round(h * scale))),
                              [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        raise ValueError('JPEG encoding failed')
    return base64.b64encode(buffer.tobytes()).decode()


def describe(result):
    status = result.get('status')
    if status == 'candidate':
        return (f'CANDIDATE {result["patient_id"]} ({result["patient_alias"]}) score {result["similarity"]:.2f}'
                f' - C confirm / R reject ({result["candidate_expires_in_seconds"]}s)')
    if status == 'confirmed':
        return f'CONFIRMED {result["patient_id"]} ({result["patient_alias"]}) - not a scan authorization. N next'
    if status == 'blocked':
        return 'BLOCKED after 3 attempts - staff assistance. N new volunteer'
    return f'{str(status).upper()} - {result.get("attempts_remaining", "?")} attempts left. SPACE retry'


def consent():
    print('Only consenting team volunteers in view. Frames stay in memory; nothing is saved.')
    return input('Confirm the volunteer consents to this recognition session; type YES: ') == 'YES'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--camera-index', type=int, required=True)
    p.add_argument('--backend', choices=['auto', 'avfoundation', 'default'], default='auto')
    a = p.parse_args()
    client = PinnedClient(json.loads((ROOT / 'data/integration/android-pairing.json').read_text()))
    try:
        health = client.call('GET', '/health')
    except (OSError, ValueError) as exc:
        raise SystemExit(f'Service unreachable ({exc}). Start: python -m src.integration.service --robot-camera --lan-host <Mac IP>')
    if not health.get('robot_frame_input'):
        raise SystemExit('Service is not in --robot-camera mode; restart it with --robot-camera.')
    print(f'Connected to {client.host}:{client.port} (certificate pinned).')
    if not consent():
        print('Consent not confirmed. Camera not opened.')
        return 1
    cam = CameraManager(a.camera_index, a.backend)
    try:
        if not cam.open(1920, 1200):
            return 1
        session = client.call('POST', '/v1/sessions', {'consent_confirmed': True})['session_id']
        result, message = {}, 'SPACE capture & recognize | Q quit'
        while True:
            frame = cam.read()
            if frame is None:
                print('Camera disconnected')
                return 1
            h, w = frame.shape[:2]
            key = show(frame, f'{w}x{h} robot camera (simulated)\n{message}\nN new volunteer | Q quit', TITLE)
            if key in (ord('q'), ord('Q')):
                return 0
            try:
                if key == 32 and result.get('status') not in ('candidate', 'confirmed', 'blocked'):
                    start = time.perf_counter()
                    result = client.call('POST', f'/v1/sessions/{session}/recognize-frame', {'jpeg_base64': robot_jpeg(frame)})
                    message = describe(result) + f' | {round((time.perf_counter() - start) * 1000)} ms'
                    print(json.dumps(result))
                elif key in (ord('c'), ord('C'), ord('r'), ord('R')) and result.get('status') == 'candidate':
                    result = client.call('POST', f'/v1/sessions/{session}/decision',
                                         {'request_id': result['request_id'], 'accepted': key in (ord('c'), ord('C'))})
                    message = describe(result)
                    print(json.dumps(result))
                elif key in (ord('n'), ord('N')):
                    cv2.destroyWindow(TITLE)
                    if not consent():
                        return 0
                    session = client.call('POST', '/v1/sessions', {'consent_confirmed': True})['session_id']
                    result, message = {}, 'SPACE capture & recognize | Q quit'
            except (OSError, ValueError) as exc:
                message = f'Request failed: {exc}. N to start a new session'
                result = {'status': 'blocked'}
                print(message)
    except KeyboardInterrupt:
        return 130
    finally:
        cam.release()
        cv2.destroyAllWindows()

if __name__ == '__main__':
    raise SystemExit(main())
