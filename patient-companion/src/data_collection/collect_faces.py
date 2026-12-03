"""Manual face collection with explicit consent and independent enrollment/test sessions."""
import argparse
import json
import math
from uuid import uuid4
import cv2
from src.data_collection.common import camera_options, capture_loop
from src.utils.file_manager import ROOT, PATIENTS, FACE_FIELDS, initialize, save_image, timestamp
from src.utils.image_quality import load_detector, assess


def main():
    p = argparse.ArgumentParser(description=__doc__)
    camera_options(p)
    p.add_argument('--patient-id', choices=PATIENTS, required=True)
    p.add_argument('--split', choices=['enrollment', 'test'], required=True)
    p.add_argument('--pose', choices=['frontal', 'slight_left', 'slight_right', 'glasses', 'different_lighting'], default='frontal')
    p.add_argument('--focus-threshold', type=float, default=100.0)
    a = p.parse_args()
    if not math.isfinite(a.focus_threshold) or a.focus_threshold < 0:
        p.error('Focus threshold must be finite and nonnegative')
    if a.width <= 0 or a.height <= 0 or a.camera_index < 0:
        p.error('Use positive dimensions and a nonnegative camera index')
    phrase = f'CONSENT {a.patient_id}'
    print('Only consenting adult team volunteers; no real patients or bystanders. Images stay local.')
    print('Confirm this volunteer explicitly agrees to local biometric enrollment AND separate test images.')
    if input(f'Type {phrase} to confirm: ').strip() != phrase:
        print('Consent not confirmed. Nothing saved; camera not opened.')
        return 1
    initialize()
    consent_dir = ROOT / 'data/consents'
    consent_dir.mkdir(exist_ok=True)
    with (consent_dir / f'{a.patient_id}_{uuid4().hex}.json').open('x') as f:
        json.dump(dict(patient_id=a.patient_id, biometric_consent=True, timestamp=timestamp(), split=a.split), f)
    detector = load_detector()
    directory = f'data/faces/{a.split}/{a.patient_id}'
    saved = len(list((ROOT / directory).glob('*.png')))
    limit = 5 if a.split == 'enrollment' else 10

    def process(frame):
        nonlocal saved
        boxes, score, rejection = assess(frame, detector, a.focus_threshold)
        display = frame.copy()
        for x, y, w, h in boxes:
            cv2.rectangle(display, (x, y), (x+w, y+h), (0, 255, 0), 2)
        def save():
            nonlocal saved
            if rejection:
                return rejection
            if saved >= limit:
                return f'Target maximum {limit} already saved for this split'
            save_image(frame, directory, dict(patient_id=a.patient_id, split=a.split, pose=a.pose,
                       camera_index=a.camera_index, face_detected=True, quality_score=round(score, 3)),
                       FACE_FIELDS, 'face_images.csv')
            saved += 1
            return f'Saved {saved}/{limit}; SPACE capture | Q quit'
        return display, f'{a.patient_id} {a.split} {a.pose} | saved {saved}/{limit}\nFocus {score:.1f} | {rejection or "Ready for manual capture"}', save
    return capture_loop(a, process)

if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, EOFError) as exc:
        raise SystemExit(f'Collection could not start: {exc}')
