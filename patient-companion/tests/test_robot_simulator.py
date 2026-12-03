import base64
import unittest
import cv2
import numpy as np
from src.integration.robot_simulator import robot_jpeg, describe


class RobotSimulatorTests(unittest.TestCase):
    def test_jpeg_matches_apk_limits(self):
        frame = np.zeros((1200, 1920, 3), dtype=np.uint8)
        decoded = cv2.imdecode(np.frombuffer(base64.b64decode(robot_jpeg(frame)), np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(decoded.shape[:2], (800, 1280))

    def test_descriptions_never_imply_authorization(self):
        confirmed = describe(dict(status='confirmed', patient_id='P001', patient_alias='Patient A'))
        self.assertIn('not a scan authorization', confirmed)
        self.assertIn('BLOCKED', describe(dict(status='blocked')))
        self.assertIn('UNKNOWN', describe(dict(status='unknown', attempts_remaining=2)))

if __name__ == '__main__':
    unittest.main()
