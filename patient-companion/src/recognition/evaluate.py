"""Build references from enrollment ONLY and evaluate untouched test images locally."""
import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from datetime import datetime, timezone
import cv2
import numpy as np
from src.utils.file_manager import ROOT, PATIENTS
from src.data_collection.generate_patients import consented
from src.recognition.engine import Engine, normalize, match


def files(root, split, patient):
    return sorted(p for p in (root / 'data/faces' / split / patient).glob('*')
                  if p.suffix.lower() in ('.png', '.jpg', '.jpeg') and p.is_file())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evaluate(root=ROOT, threshold=.363, margin=.05):
    engine = Engine(root / 'models')
    identities, templates, enrollment, hashes = [], [], [], set()
    for patient in PATIENTS:
        if not consented(root, patient):
            raise ValueError(f'Missing consent for {patient}')
        vectors = []
        for path in files(root, 'enrollment', patient):
            hashes.add(digest(path))
            row = dict(patient_id=patient, image_path=path.relative_to(root).as_posix())
            try:
                feature, _ = engine.extract(cv2.imread(str(path)))
                vectors.append(feature)
                row['status'] = 'accepted'
            except (ValueError, cv2.error) as exc:
                row['status'] = str(exc)
            enrollment.append(row)
        if len(vectors) < 3:
            raise ValueError(f'{patient}: only {len(vectors)} usable enrollment photos; need at least 3')
        identities.append(patient)
        templates.append(normalize(np.mean(vectors, axis=0)))
    rows = []
    for patient in PATIENTS:
        for path in files(root, 'test', patient):
            if digest(path) in hashes:
                raise ValueError(f'Exact enrollment/test duplicate: {path.name}')
            row = dict(expected=patient, image_path=path.relative_to(root).as_posix(),
                       prediction='unknown', candidate='', score='', margin='', error='')
            try:
                feature, _ = engine.extract(cv2.imread(str(path)))
                row.update(match(feature, identities, templates, threshold, margin))
            except (ValueError, cv2.error) as exc:
                row['error'] = str(exc)
            row['correct'] = row['prediction'] == patient
            rows.append(row)
    if not rows:
        raise ValueError('No test photos available')
    confusion = {p: dict(Counter(r['prediction'] for r in rows if r['expected'] == p)) for p in PATIENTS}
    summary = dict(total=len(rows), correct=sum(r['correct'] for r in rows),
                   wrong_identity=sum(r['prediction'] not in (r['expected'], 'unknown') for r in rows),
                   unknown=sum(r['prediction'] == 'unknown' for r in rows),
                   extraction_errors=sum(bool(r['error']) for r in rows),
                   threshold=threshold, minimum_margin=margin, confusion=confusion,
                   limitations='Enrolled volunteers only; unknown-person false-accept rate and liveness not tested. No clinical authorization.',
                   model_sha256={p.name: digest(p) for p in (root / 'models').glob('*.onnx')})
    summary['accuracy'] = summary['correct'] / len(rows)
    output = root / 'data/recognition' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    output.mkdir(parents=True)
    with (output / 'results.csv').open('x', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    (output / 'summary.json').write_text(json.dumps(summary, indent=2))
    (output / 'enrollment.json').write_text(json.dumps(enrollment, indent=2))
    np.savez(output / 'gallery.npz', identities=np.array(identities), templates=np.array(templates),
             threshold=threshold, margin=margin)
    print(json.dumps(summary, indent=2))
    print('Report and local biometric gallery:', output.relative_to(root))
    return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--threshold', type=float, default=.363)
    p.add_argument('--margin', type=float, default=.05)
    a = p.parse_args()
    if not -1 <= a.threshold <= 1 or not 0 <= a.margin <= 2:
        p.error('threshold must be -1..1; margin must be 0..2')
    try:
        evaluate(threshold=a.threshold, margin=a.margin)
    except (OSError, ValueError, RuntimeError, cv2.error) as exc:
        p.exit(1, f'{exc}\n')

if __name__ == '__main__':
    main()
