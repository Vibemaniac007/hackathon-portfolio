import unittest
from unittest.mock import Mock
from io import BytesIO
from urllib.error import HTTPError
import cv2
import numpy as np
from src.integration.gateway_camera import GatewayCamera


class GatewayCameraTests(unittest.TestCase):
    def camera(self, **headers):
        _, jpeg = cv2.imencode('.jpg', np.zeros((24, 32, 3), dtype=np.uint8))
        response = BytesIO(jpeg.tobytes())
        response.headers = {'Content-Type': 'image/jpeg', 'Date': 'Fri, 23 Oct 2026 15:00:02 GMT',
                            'X-Received-At': '2026-10-23T15:00:01Z'}
        response.headers.update(headers)
        opener = Mock()
        opener.open.return_value = response
        return GatewayCamera('http://10.1.1.1:3000', 'assigned/robot', opener=opener)

    def test_fresh_frame_and_encoded_robot_id(self):
        camera = self.camera()
        self.assertIn('assigned%2Frobot', camera.url)
        self.assertEqual(camera.snapshot().shape, (24, 32, 3))

    def test_stale_or_missing_timestamp_rejected(self):
        for stamp in ['2026-10-23T14:59:00Z', '', '2026-10-23T15:00:01']:
            with self.assertRaises(RuntimeError):
                self.camera(**{'X-Received-At': stamp}).snapshot()

    def test_non_image_rejected(self):
        with self.assertRaises(RuntimeError):
            self.camera(**{'Content-Type': 'text/html'}).snapshot()

    def test_offline_rejected(self):
        camera = self.camera()
        camera.opener.open.side_effect = HTTPError(camera.url, 503, 'Unavailable', {}, None)
        with self.assertRaisesRegex(RuntimeError, '503'):
            camera.snapshot()

    def test_invalid_gateway_rejected(self):
        for url in ['http://example.com', 'http://127.0.0.1', 'http://10.1.1.1/docs', 'http://user:pass@10.1.1.1']:
            with self.assertRaises(ValueError):
                GatewayCamera(url, 'robot')
