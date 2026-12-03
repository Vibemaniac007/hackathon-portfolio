import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from src.demo import preflight
from src.utils.file_manager import initialize


class PreflightTests(unittest.TestCase):
    def test_empty_project_is_not_ready(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            initialize(root)
            results = preflight.run(root)
        failures = [message for status, message in results if status == 'FAIL']
        self.assertTrue(any('missing' in m and '.onnx' in m for m in failures))
        self.assertTrue(any('No recognition gallery' in m for m in failures))
        self.assertTrue(any('faces/enrollment/P001: 0' in m for m in failures))

    def test_camera_failure_reported_without_saving(self):
        with patch.object(preflight.CameraManager, 'open', return_value=False):
            (status, message), = preflight.check_camera(7)
        self.assertEqual(status, 'FAIL')
        self.assertIn('index 7', message)

if __name__ == '__main__':
    unittest.main()
