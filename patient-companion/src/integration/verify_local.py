"""Loopback HTTP integration check with real enrolled test images, no camera or external API."""
import csv
import argparse
import base64
import ssl
import tempfile
import hashlib
from pathlib import Path
import http.client
import json
import secrets
import threading
from http.server import HTTPServer
import cv2
from src.integration.service import RecognitionBackend, Sessions, handler_for, local_tls
from src.utils.file_manager import ROOT, PATIENTS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tls', action='store_true', help='Exercise HTTPS with a temporary local certificate')
    parser.add_argument('--robot-frames', action='store_true', help='Send JPEG payloads through the v2 endpoint')
    args = parser.parse_args()
    backend = RecognitionBackend()
    current = [None]
    def recognize():
        backend.frames.update(current[0])
        return backend()
    sessions = Sessions(recognize, backend.eligible)
    token = secrets.token_urlsafe(32)
    server = HTTPServer(('127.0.0.1', 0), handler_for(sessions, token, backend.from_frame if args.robot_frames else None))
    temporary = tempfile.TemporaryDirectory()
    tls_context = None
    certificate_pin = None
    if args.tls:
        server_context, certificate_pin = local_tls(Path(temporary.name))
        server.socket = server_context.wrap_socket(server.socket, server_side=True)
        tls_context = ssl.create_default_context(cafile=str(Path(temporary.name) / 'server-cert.pem'))
        tls_context.check_hostname = False  # Exact local certificate trust + fingerprint below.
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    def call(method, route, body=None, authorized=True, origin=None):
        conn = (http.client.HTTPSConnection('127.0.0.1', server.server_port, timeout=10, context=tls_context)
                if args.tls else http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=10))
        headers = {'Content-Type': 'application/json'}
        if authorized:
            headers['Authorization'] = 'Bearer '+token
        if origin:
            headers['Origin'] = origin
        try:
            if args.tls:
                conn.connect()
                assert hashlib.sha256(conn.sock.getpeercert(binary_form=True)).hexdigest() == certificate_pin
            conn.request(method, route, body=None if body is None else json.dumps(body), headers=headers)
            response = conn.getresponse()
            assert response.getheader('Cache-Control') == 'no-store'
            return response.status, json.loads(response.read())
        finally:
            conn.close()
    results = []
    try:
        assert call('GET', '/health', authorized=False)[0] == 401
        assert call('GET', '/health', origin='https://example.invalid')[0] == 403
        assert call('GET', '/health')[0] == 200
        assert call('POST', '/v1/sessions', {'consent_confirmed': False})[0] == 400
        for person in PATIENTS:
            photo = sorted((ROOT / 'data/faces/test' / person).glob('*.png'))[0]
            current[0] = cv2.imread(str(photo))
            status, session = call('POST', '/v1/sessions', {'consent_confirmed': True})
            assert status == 200
            sid = session['session_id']
            if args.robot_frames:
                image = current[0]
                h, w = image.shape[:2]
                image = cv2.resize(image, (round(w*min(1,1280/max(h,w))), round(h*min(1,1280/max(h,w)))))
                ok, jpeg = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, 90])
                assert ok
                assert call('POST', f'/v1/sessions/{sid}/recognize-frame', {'jpeg_base64':'invalid'})[0] == 400
                status, result = call('POST', f'/v1/sessions/{sid}/recognize-frame', {'jpeg_base64': base64.b64encode(jpeg).decode()})
            else:
                status, result = call('POST', f'/v1/sessions/{sid}/recognize', {})
            assert status == 200 and result['status'] == 'candidate', result
            assert result['patient_id'] == person and not result['identity_confirmed'], result
            decision = {'request_id': result['request_id'], 'accepted': True}
            status, confirmed = call('POST', f'/v1/sessions/{sid}/decision', decision)
            assert status == 200 and confirmed['identity_confirmed'] and not confirmed['clinical_scan_authorized']
            assert call('POST', f'/v1/sessions/{sid}/decision', decision)[0] == 409
            results.append(dict(patient_id=person, status='passed', elapsed_ms=result['elapsed_ms']))
        folder = ROOT / 'data/integration'
        folder.mkdir(exist_ok=True)
        report = dict(robot_frame_upload=args.robot_frames, mode='real model + existing test photo + loopback ' + ('HTTPS' if args.tls else 'HTTP') + '; no camera', results=results,
                      checks=['auth_required', 'browser_origin_rejected', 'no_store', 'consent_required',
                              'candidate_not_confirmed', 'operator_confirmation', 'duplicate_confirmation_rejected'],
                      external_requests=0)
        (folder / ('robot_frame_verification.json' if args.robot_frames else 'tls_verification.json' if args.tls else 'local_verification.json')).write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))
    finally:
        server.shutdown(); thread.join(timeout=5); server.server_close(); temporary.cleanup()

if __name__ == '__main__':
    main()
