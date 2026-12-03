"""Print local dataset counts and check metadata references without displaying photos."""
import csv
from src.utils.file_manager import ROOT, PATIENTS, ROOMS


def main():
    errors = 0
    for split in ('enrollment', 'test'):
        for patient in PATIENTS:
            print(split, patient, len(list((ROOT / 'data/faces' / split / patient).glob('*.png'))))
    for room in ROOMS:
        for label in ('ready', 'not_ready'):
            print(room, label, len(list((ROOT / 'data/ct_rooms' / room / label).glob('*.png'))))
    for name in ('room_images.csv', 'face_images.csv', 'patients.csv', 'appointments.csv', 'ct_rooms.csv'):
        path = ROOT / 'data' / name
        if not path.exists():
            print(name, 'not generated yet')
            continue
        with path.open(newline='') as f:
            rows = list(csv.DictReader(f))
        print(name, len(rows), 'rows')
        for row in rows:
            ref = row.get('image_path') or row.get('reference_photo')
            if ref and not (ROOT / ref).is_file():
                errors += 1
                print('MISSING:', ref)
    print('Missing references:', errors)
    return bool(errors)

if __name__ == '__main__':
    raise SystemExit(main())
