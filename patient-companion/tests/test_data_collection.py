import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import cv2
import numpy as np
from src.utils.file_manager import initialize, save_image, ROOM_FIELDS
from src.utils.image_quality import assess, load_detector
from src.data_collection.generate_patients import generate
from src.camera.camera_manager import CameraManager


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        initialize(self.root)
        self.frame = np.random.default_rng(0).integers(0, 256, (120, 192, 3), dtype=np.uint8)

    def save(self):
        return save_image(self.frame, 'data/ct_rooms/CT_01/ready',
            dict(room_id='CT_01', label='ready', deviation_type='', viewpoint='front',
                 width=192, height=120, camera_index=1), ROOM_FIELDS, 'room_images.csv', self.root)

    def test_full_resolution_unique_csv(self):
        a, b = self.save(), self.save()
        self.assertNotEqual(a['image_id'], b['image_id'])
        np.testing.assert_array_equal(cv2.imread(str(self.root / a['image_path'])), self.frame)
        with (self.root / 'data/room_images.csv').open() as f:
            self.assertEqual(len(list(csv.DictReader(f))), 2)
        self.assertFalse(Path(a['image_path']).is_absolute())

    def test_metadata_failure_rolls_back_image(self):
        (self.root / 'data/room_images.csv').write_text('wrong,header\n')
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(list((self.root / 'data/ct_rooms/CT_01/ready').glob('*.png')), [])

    def test_face_count_and_quality(self):
        detector = Mock()
        for boxes in ([], [(0, 0, 60, 60), (60, 0, 60, 60)]):
            detector.detectMultiScale.return_value = boxes
            self.assertTrue(assess(self.frame, detector)[2])
        detector.detectMultiScale.return_value = [(0, 0, 60, 60)]
        self.assertTrue(assess(np.zeros_like(self.frame), detector)[2])
        self.assertEqual(assess(self.frame, detector)[2], '')
        self.assertFalse(load_detector().empty())

    def test_generation_uses_enrollment_only_and_consent(self):
        for i in range(3):
            cv2.imwrite(str(self.root / f'data/faces/enrollment/P001/{i}.png'), self.frame)
        cv2.imwrite(str(self.root / 'data/faces/test/P002/test.png'), self.frame)
        output = self.root / 'report'
        self.assertEqual(generate(self.root, output), (1, 0))
        with (output / 'patients.csv').open() as f:
            row = next(csv.DictReader(f))
        self.assertEqual(row['biometric_consent'], 'False')
        self.assertEqual(row['enrollment_image_count'], '3')
        self.assertTrue((self.root / row['reference_photo']).is_file())
        (self.root / 'data/consents').mkdir()
        (self.root / 'data/consents/P001_test.json').write_text(json.dumps(dict(patient_id='P001', biometric_consent=True)))
        self.assertEqual(generate(self.root, self.root / 'consented'), (1, 1))
        original = (output / 'patients.csv').read_bytes()
        with self.assertRaises(FileExistsError):
            generate(self.root, output)
        self.assertEqual((output / 'patients.csv').read_bytes(), original)

    def test_empty_dataset(self):
        self.assertEqual(generate(self.root), (0, 0))

    def test_camera_disconnection_and_release(self):
        cap = Mock()
        cap.isOpened.return_value = True
        cap.read.return_value = (False, None)
        with patch('src.camera.camera_manager.cv2.VideoCapture', return_value=cap):
            cam = CameraManager(1, 'default')
            self.assertTrue(cam.open())
            self.assertIsNone(cam.read())
            cam.release()
            cap.release.assert_called_once()

    def test_face_capture_gates_and_manual_save(self):
        from src.data_collection import collect_faces
        detector = Mock()
        detector.detectMultiScale.return_value = []

        def fake_loop(args, process):
            _, _, save = process(self.frame)
            self.assertIn('Exactly one', save())
            detector.detectMultiScale.return_value = [(0, 0, 60, 60), (60, 0, 60, 60)]
            self.assertIn('Exactly one', process(self.frame)[2]())
            detector.detectMultiScale.return_value = [(0, 0, 60, 60)]
            self.assertIn('blurry', process(np.zeros_like(self.frame))[2]())
            self.assertFalse(list((self.root / 'data/faces/enrollment/P001').glob('*.png')))
            self.assertIn('Saved 1', process(self.frame)[2]())
            return 0

        real_save = save_image
        def local_save(*args):
            return real_save(*args, root=self.root)
        with patch('sys.argv', ['collect_faces', '--camera-index', '1', '--patient-id', 'P001', '--split', 'enrollment']), \
             patch('builtins.input', return_value='CONSENT P001'), \
             patch.object(collect_faces, 'ROOT', self.root), \
             patch.object(collect_faces, 'initialize', lambda: initialize(self.root)), \
             patch.object(collect_faces, 'load_detector', return_value=detector), \
             patch.object(collect_faces, 'save_image', side_effect=local_save), \
             patch.object(collect_faces, 'capture_loop', side_effect=fake_loop):
            self.assertEqual(collect_faces.main(), 0)
        self.assertEqual(len(list((self.root / 'data/faces/enrollment/P001').glob('*.png'))), 1)
        self.assertFalse(list((self.root / 'data/faces/test/P001').glob('*.png')))

    def test_consent_refusal_never_opens_camera(self):
        from src.data_collection.collect_faces import main
        with patch('sys.argv', ['collect_faces', '--camera-index', '1', '--patient-id', 'P001', '--split', 'enrollment']), \
             patch('builtins.input', return_value='NO'), \
             patch('src.data_collection.collect_faces.capture_loop') as loop:
            self.assertEqual(main(), 1)
            loop.assert_not_called()

    def test_collectors_require_explicit_camera_index(self):
        from src.data_collection import collect_faces, collect_rooms
        for module, argv in [(collect_rooms, ['collect_rooms', '--room-id', 'CT_01', '--label', 'ready', '--viewpoint', 'front']),
                             (collect_faces, ['collect_faces', '--patient-id', 'P001', '--split', 'enrollment'])]:
            with patch('sys.argv', argv), patch('sys.stderr'), \
                 patch.object(module, 'capture_loop') as loop, self.assertRaises(SystemExit):
                module.main()
            loop.assert_not_called()

    def test_smoke_test_never_auto_picks_camera(self):
        from src.camera import camera_test
        from src.camera.camera_manager import CameraInfo
        found = [CameraInfo(0, 'AVFoundation', 1920, 1080), CameraInfo(1, 'AVFoundation', 1920, 1200)]
        with patch('sys.argv', ['camera_test']), patch('builtins.print'), \
             patch.object(camera_test, 'device_names', return_value=[]), \
             patch.object(camera_test.CameraManager, 'discover', return_value=found), \
             patch.object(camera_test.CameraManager, 'open') as opened:
            self.assertEqual(camera_test.main(), 2)
            opened.assert_not_called()

    def test_device_names_parses_system_profiler(self):
        from src.camera import camera_manager
        report = ('Camera:\n\n    MacBook Air Camera:\n\n      Model ID: MacBook Air Camera\n\n'
                  '    Global Shutter Camera:\n\n      Model ID: UVC Camera VendorID_1\n')
        with patch.object(camera_manager.platform, 'system', return_value='Darwin'), \
             patch.object(camera_manager.subprocess, 'run', return_value=Mock(stdout=report)):
            self.assertEqual(camera_manager.device_names(), ['MacBook Air Camera', 'Global Shutter Camera'])

if __name__ == '__main__':
    unittest.main()
