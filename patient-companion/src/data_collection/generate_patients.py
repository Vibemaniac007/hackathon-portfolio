"""Generate fictional records from actual local enrollment images, without overwriting."""
import argparse
import csv
import json
from datetime import date
from pathlib import Path
import cv2
from src.utils.file_manager import ROOT, PATIENTS, ROOMS, timestamp

PATIENT_FIELDS = 'patient_id patient_alias age_group preferred_language mobility_preference reference_photo enrollment_image_count biometric_consent registration_status'.split()
APPOINTMENT_FIELDS = 'appointment_id patient_id appointment_date appointment_time ct_room_id changing_required appointment_status'.split()
CT_FIELDS = 'room_id room_name visual_readiness_status staff_confirmation last_updated'.split()


def consented(root, patient):
    for path in (root / 'data/consents').glob(f'{patient}_*.json'):
        try:
            record = json.loads(path.read_text())
            if record.get('patient_id') == patient and record.get('biometric_consent') is True:
                return True
        except (ValueError, OSError):
            continue
    return False


def generate(root=ROOT, output=None, appointment_date='2026-10-24'):
    root = Path(root)
    output = Path(output) if output else root / 'data'
    date.fromisoformat(appointment_date)
    patients, appointments = [], []
    for i, patient in enumerate(PATIENTS):
        folder = root / 'data/faces/enrollment' / patient
        photos = sorted(p for p in folder.glob('*') if p.suffix.lower() in ('.png', '.jpg', '.jpeg')
                        and p.is_file() and not p.is_symlink() and cv2.imread(str(p)) is not None)
        if not photos:
            continue
        consent = consented(root, patient)
        registered = consent and 3 <= len(photos) <= 5
        patients.append(dict(zip(PATIENT_FIELDS, [patient, f'Patient {chr(65+i)}', 'Adult', 'English',
            'Normal', photos[0].relative_to(root).as_posix(), len(photos), consent,
            'Registered' if registered else 'NeedsReview'])))
        if registered:
            appointments.append(dict(zip(APPOINTMENT_FIELDS, [f'DEMO-{patient}', patient, appointment_date,
                f'10:{i*10:02d}', ROOMS[i % 3], False, 'DemoScheduled'])))
    rooms = [dict(zip(CT_FIELDS, [r, f'Demo CT Room {i+1}', 'unknown', 'Pending', timestamp()]))
             for i, r in enumerate(ROOMS)]
    tables = [('patients.csv', PATIENT_FIELDS, patients), ('appointments.csv', APPOINTMENT_FIELDS, appointments),
              ('ct_rooms.csv', CT_FIELDS, rooms)]
    output.mkdir(parents=True, exist_ok=True)
    for name, _, _ in tables:
        if (output / name).exists():
            raise FileExistsError(f'{output / name} exists; use --output-dir with a new folder')
    created = []
    try:
        for name, fields, rows in tables:
            with (output / name).open('x', newline='') as f:
                created.append(output / name)
                writer = csv.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
    except Exception:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    return len(patients), len(appointments)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output-dir', type=Path)
    p.add_argument('--appointment-date', default='2026-10-24', help='Fictional demo date, YYYY-MM-DD')
    a = p.parse_args()
    try:
        patients, appointments = generate(output=a.output_dir, appointment_date=a.appointment_date)
    except (OSError, ValueError) as exc:
        p.exit(1, f'{exc}\n')
    print(f'Wrote {patients} patients, {appointments} fictional appointments, and 3 unknown room statuses.')
    if not patients:
        print('No enrollment images found. No patient identities or image filenames invented.')

if __name__ == '__main__':
    main()
