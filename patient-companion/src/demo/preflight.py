"""Pre-demo checklist: models, dataset, consent, recognition gallery and (optionally) camera. Saves nothing."""
import argparse
import csv
import hashlib
import json
import shutil
import time
import cv2
import numpy as np
from src.utils.file_manager import ROOT, PATIENTS, ROOMS
from src.data_collection.generate_patients import consented
from src.recognition.download_models import MODELS
from src.camera.camera_manager import CameraManager

TARGETS = {'enrollment': (3, 5), 'test': (5, 10)}


def images(folder):
    return [p for p in folder.glob('*') if p.suffix.lower() in ('.png', '.jpg', '.jpeg')]


def check_models(root):
    for name, (_, expected) in MODELS.items():
        path = root / 'models' / name
        if not path.is_file():
            yield 'FAIL', f'{name} missing; run python -m src.recognition.download_models'
        elif hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            yield 'FAIL', f'{name} checksum mismatch'
        else:
            yield 'PASS', f'{name} verified'


def check_dataset(root):
    for split, (low, high) in TARGETS.items():
        for patient in PATIENTS:
            n = len(images(root / 'data/faces' / split / patient))
            yield ('PASS' if low <= n <= high else 'FAIL'), f'faces/{split}/{patient}: {n} images (target {low}-{high})'
    for room in ROOMS:
        counts = [len(images(root / 'data/ct_rooms' / room / label)) for label in ('ready', 'not_ready')]
        yield ('PASS' if all(counts) else 'FAIL'), f'ct_rooms/{room}: {counts[0]} ready, {counts[1]} not_ready'
    if (root / 'data/ct_demo_duplicates.json').is_file():
        yield 'WARN', 'CT_02/CT_03 are copies of CT_01 (demo fixtures, not independent rooms)'
    for name in ('room_images.csv', 'face_images.csv', 'patients.csv', 'appointments.csv', 'ct_rooms.csv'):
        path = root / 'data' / name
        if not path.is_file():
            yield 'FAIL', f'{name} missing'
            continue
        with path.open(newline='') as f:
            rows = list(csv.DictReader(f))
        missing = sum(1 for r in rows if (r.get('image_path') or r.get('reference_photo'))
                      and not (root / (r.get('image_path') or r.get('reference_photo'))).is_file())
        yield ('FAIL' if missing else 'PASS'), f'{name}: {len(rows)} rows, {missing} missing image references'


def check_consent_and_gallery(root):
    for patient in PATIENTS:
        yield ('PASS' if consented(root, patient) else 'FAIL'), f'{patient} consent record'
    runs = sorted((root / 'data/recognition').glob('*/gallery.npz'))
    if not runs:
        yield 'FAIL', 'No recognition gallery; run python -m src.recognition.evaluate'
        return
    gallery = runs[-1]
    with np.load(gallery, allow_pickle=False) as g:
        identities = sorted(str(i) for i in g['identities'])
    yield ('PASS' if identities == sorted(PATIENTS) else 'FAIL'), f'gallery {gallery.parent.name}: {", ".join(identities)}'
    newest = max((p.stat().st_mtime for patient in PATIENTS
                  for p in images(root / 'data/faces/enrollment' / patient)), default=0)
    if newest > gallery.stat().st_mtime:
        yield 'WARN', 'Enrollment images changed after the gallery was built; rerun evaluate'
    summary = gallery.parent / 'summary.json'
    if summary.is_file():
        s = json.loads(summary.read_text())
        yield 'PASS', (f'evaluation: {s["correct"]}/{s["total"]} correct, {s["wrong_identity"]} wrong, '
                       f'{s["unknown"]} unknown, {s["extraction_errors"]} errors')


def check_camera(index, frames=30):
    cam = CameraManager(index)
    try:
        if not cam.open(1920, 1200):
            yield 'FAIL', f'camera index {index} did not open (permission, cable, or another app using it)'
            return
        start, shape = time.perf_counter(), None
        for _ in range(frames):
            frame = cam.read()
            if frame is None:
                yield 'FAIL', f'camera index {index} stopped returning frames'
                return
            shape = frame.shape[:2]
        fps = frames / max(time.perf_counter() - start, .001)
        h, w = shape
        yield ('PASS' if (w, h) == (1920, 1200) else 'WARN'), (
            f'camera index {index}: {w}x{h} at {fps:.1f} FPS'
            + ('' if (w, h) == (1920, 1200) else ' - not 1920x1200, may not be the SVPRO'))
    finally:
        cam.release()


def run(root=ROOT, camera_index=None):
    results = [('PASS', f'OpenCV {cv2.__version__}')]
    results += list(check_models(root)) + list(check_dataset(root)) + list(check_consent_and_gallery(root))
    free_gb = shutil.disk_usage(root).free / 1e9
    results.append(('PASS' if free_gb > 2 else 'WARN', f'{free_gb:.1f} GB free disk'))
    if camera_index is not None:
        results += list(check_camera(camera_index))
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--camera-index', type=int, help='Also test this camera (no frames saved)')
    a = p.parse_args()
    results = run(camera_index=a.camera_index)
    for status, message in results:
        print(f'[{status}] {message}')
    failures = sum(status == 'FAIL' for status, _ in results)
    print(f'\n{"READY" if not failures else f"NOT READY: {failures} failure(s)"} - no images saved.')
    return 1 if failures else 0

if __name__ == '__main__':
    raise SystemExit(main())
