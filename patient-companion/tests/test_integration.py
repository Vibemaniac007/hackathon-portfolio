import json
import unittest
from unittest.mock import Mock
from src.integration.service import Sessions, ApiError


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.
        self.backend = Mock(return_value=dict(status='candidate', patient_id='P001', patient_alias='Patient A', similarity=.8))
        self.eligible = Mock(return_value=True)
        self.sessions = Sessions(self.backend, self.eligible, clock=lambda: self.now)
        self.sid = self.sessions.create(True)['session_id']

    def test_consent_required(self):
        for consent in (False, 'true', 1, None):
            with self.assertRaises(ApiError):
                self.sessions.create(consent)

    def test_candidate_is_not_confirmation_and_confirm_once(self):
        result = self.sessions.attempt(self.sid)
        self.assertFalse(result['identity_confirmed'])
        self.assertTrue(result['confirmation_required'])
        accepted = self.sessions.decide(self.sid, result['request_id'], True)
        self.assertTrue(accepted['identity_confirmed'])
        self.assertFalse(accepted['clinical_scan_authorized'])
        with self.assertRaises(ApiError):
            self.sessions.decide(self.sid, result['request_id'], True)
        with self.assertRaises(ApiError):
            self.sessions.attempt(self.sid)

    def test_wrong_session_request_cannot_confirm(self):
        a = self.sessions.attempt(self.sid)
        sid2 = self.sessions.create(True)['session_id']
        self.sessions.attempt(sid2)
        with self.assertRaises(ApiError):
            self.sessions.decide(sid2, a['request_id'], True)

    def test_rejections_lock_after_three(self):
        for _ in range(3):
            r = self.sessions.attempt(self.sid)
            final = self.sessions.decide(self.sid, r['request_id'], False)
        self.assertEqual(final['status'], 'blocked')
        with self.assertRaises(ApiError):
            self.sessions.attempt(self.sid)
        self.assertEqual(self.backend.call_count, 3)

    def test_unknown_and_errors_block(self):
        self.backend.return_value = dict(status='unknown', reason='no_face')
        self.assertEqual(self.sessions.attempt(self.sid)['status'], 'unknown')
        self.backend.side_effect = RuntimeError('camera disconnected')
        self.assertEqual(self.sessions.attempt(self.sid)['status'], 'error')
        self.assertEqual(self.sessions.attempt(self.sid)['status'], 'blocked')

    def test_stale_and_expired(self):
        r = self.sessions.attempt(self.sid)
        self.now += 31
        with self.assertRaises(ApiError) as exc:
            self.sessions.decide(self.sid, r['request_id'], True)
        self.assertEqual(exc.exception.status, 410)
        self.now += 100
        with self.assertRaises(ApiError):
            self.sessions.attempt(self.sid)

    def test_late_inference_rejected(self):
        def delayed():
            self.now += 4
            return dict(status='candidate', patient_id='P001')
        self.backend.side_effect = delayed
        r = self.sessions.attempt(self.sid)
        self.assertEqual(r['status'], 'error')
        self.assertEqual(r['reason'], 'recognition_deadline_exceeded')
        self.assertFalse(r['identity_confirmed'])

    def test_consent_rechecked_at_confirmation(self):
        r = self.sessions.attempt(self.sid)
        self.eligible.return_value = False
        with self.assertRaises(ApiError):
            self.sessions.decide(self.sid, r['request_id'], True)

if __name__ == '__main__':
    unittest.main()

class FreshFrameTests(unittest.TestCase):
    def test_missing_stale_disconnected_frames_rejected(self):
        import numpy as np
        from src.integration.service import LatestFrame
        now = [0.]
        buffer = LatestFrame(clock=lambda: now[0])
        with self.assertRaises(RuntimeError):
            buffer.snapshot()
        image = np.zeros((10, 10, 3), dtype=np.uint8)
        buffer.update(image)
        image[:] = 255
        self.assertEqual(int(buffer.snapshot().max()), 0)
        copy = buffer.snapshot()
        copy[:] = 100
        self.assertEqual(int(buffer.snapshot().max()), 0)
        now[0] = .6
        with self.assertRaises(RuntimeError):
            buffer.snapshot()
        buffer.update(image)
        buffer.update(None)
        with self.assertRaises(RuntimeError):
            buffer.snapshot()

    def test_request_uses_ready_frame_without_reopening_camera(self):
        import numpy as np
        from src.integration.service import LatestFrame, RecognitionBackend
        from unittest.mock import patch
        backend = RecognitionBackend.__new__(RecognitionBackend)
        backend.frames = LatestFrame()
        backend.frames.update(np.zeros((10, 10, 3), dtype=np.uint8))
        backend.from_frame = Mock(return_value={'status': 'unknown'})
        with patch('src.integration.service.CameraManager') as camera:
            self.assertEqual(backend(), {'status': 'unknown'})
            camera.assert_not_called()
        backend.from_frame.assert_called_once()

class LanBindingTests(unittest.TestCase):
    def test_only_explicit_private_ipv4(self):
        from src.integration.service import private_lan
        for address in ('192.168.1.2', '10.1.2.3', '172.16.0.1', '172.31.255.254'):
            self.assertTrue(private_lan(address))
        for address in ('0.0.0.0', '127.0.0.1', '8.8.8.8', '172.32.0.1', 'localhost', '::1', '192.168.1.999'):
            self.assertFalse(private_lan(address))

class RobotFrameTests(unittest.TestCase):
    def test_valid_and_invalid_jpeg(self):
        import base64
        import cv2
        import numpy as np
        from src.integration.service import decode_robot_jpeg
        ok, jpeg = cv2.imencode('.jpg', np.zeros((24, 32, 3), dtype=np.uint8))
        self.assertTrue(ok)
        frame = decode_robot_jpeg(base64.b64encode(jpeg).decode())
        self.assertEqual(frame.shape, (24, 32, 3))
        for bad in (None, '', 'invalid', 'x'*2800001, base64.b64encode(b'not an image').decode()):
            with self.assertRaises(ApiError):
                decode_robot_jpeg(bad)

    def test_oversized_dimensions_rejected_before_decode(self):
        import base64
        from unittest.mock import patch
        from src.integration.service import decode_robot_jpeg
        raw=b'\xff\xd8\xff\xc0\x00\x08\x08\xff\xff\xff\xff\x03'
        with patch('src.integration.service.cv2.imdecode') as decode:
            with self.assertRaises(ApiError):
                decode_robot_jpeg(base64.b64encode(raw).decode())
            decode.assert_not_called()

    def test_remote_frame_attempt_has_same_confirmation_gate(self):
        sessions=Sessions(lambda: {'status':'unknown'})
        sid=sessions.create(True)['session_id']
        result=sessions.attempt(sid, lambda: {'status':'candidate','patient_id':'P001','patient_alias':'Patient A'})
        self.assertFalse(result['identity_confirmed'])
        self.assertTrue(sessions.decide(sid,result['request_id'],True)['identity_confirmed'])
