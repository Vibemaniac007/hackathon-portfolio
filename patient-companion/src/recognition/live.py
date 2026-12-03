"""Local live recognition demo; predictions are suggestions, never workflow approval."""
import argparse
from pathlib import Path
import cv2
import numpy as np
from src.utils.file_manager import ROOT
from src.data_collection.generate_patients import consented
from src.camera.camera_manager import CameraManager
from src.camera.preview import show
from src.recognition.engine import Engine, match


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--camera-index', type=int, required=True)
    p.add_argument('--gallery', type=Path, help='Path to a generated gallery.npz; defaults to latest evaluation')
    a = p.parse_args()
    candidates = sorted((ROOT / 'data/recognition').glob('*/gallery.npz'))
    gallery_path = a.gallery or (candidates[-1] if candidates else None)
    if gallery_path is None:
        p.exit(1, 'Run python -m src.recognition.evaluate first.\n')
    print('Consenting volunteers only. No images saved; no liveness detection. Q quits.')
    if input('Confirm everyone in view consents to this live recognition demo; type YES: ') != 'YES':
        return 1
    cam = CameraManager(a.camera_index)
    try:
        with np.load(gallery_path, allow_pickle=False) as gallery:
            identities, templates = gallery['identities'], gallery['templates']
            threshold, margin = float(gallery['threshold']), float(gallery['margin'])
        if not all(consented(ROOT, str(person)) for person in identities):
            raise ValueError('Gallery contains an identity without local consent evidence')
        engine = Engine()
        if not cam.open(1920, 1200):
            return 1
        while True:
            frame = cam.read()
            if frame is None:
                raise RuntimeError('Camera disconnected')
            display = frame.copy()
            try:
                feature, face = engine.extract(frame)
                result = match(feature, identities, templates, threshold, margin)
                text = f'{result["prediction"]} | cosine {result["score"]:.3f} | gap {result["margin"]:.3f}'
                x, y, w, h = face[:4].astype(int)
                cv2.rectangle(display, (x, y), (x+w, y+h), (0, 255, 0), 2)
            except ValueError as exc:
                text = f'unknown | {exc}'
            if show(display, text + '\nDemo suggestion: operator must confirm identity | Q quit', 'Offline recognition') in (ord('q'), ord('Q')):
                return 0
    except (OSError, ValueError, RuntimeError, cv2.error) as exc:
        print('Recognition stopped:', exc)
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        cam.release()
        cv2.destroyAllWindows()

if __name__ == '__main__':
    raise SystemExit(main())
