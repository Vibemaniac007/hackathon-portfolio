"""Local, exclusive image writes with locked CSV append and rollback."""
import csv
import fcntl
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import cv2

ROOT = Path(__file__).resolve().parents[2]
ROOMS = ('CT_01', 'CT_02', 'CT_03')
PATIENTS = ('P001', 'P002', 'P003', 'P004', 'P005')
ROOM_FIELDS = 'image_id room_id label deviation_type viewpoint image_path timestamp width height camera_index'.split()
FACE_FIELDS = 'image_id patient_id split pose image_path timestamp camera_index face_detected quality_score'.split()


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def initialize(root=ROOT):
    for room in ROOMS:
        for label in ('ready', 'not_ready'):
            (root / 'data/ct_rooms' / room / label).mkdir(parents=True, exist_ok=True)
    for split in ('enrollment', 'test'):
        for patient in PATIENTS:
            (root / 'data/faces' / split / patient).mkdir(parents=True, exist_ok=True)


def save_image(frame, directory, metadata, fields, csv_name, root=ROOT):
    image_id = uuid4().hex
    relative = Path(directory) / f'{image_id}.png'
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    ok, encoded = cv2.imencode('.png', frame)
    if not ok:
        raise OSError('PNG encoding failed')
    row = dict(metadata, image_id=image_id, image_path=relative.as_posix(), timestamp=timestamp())
    with target.open('xb') as stream:
        try:
            stream.write(encoded.tobytes())
            stream.flush()
        except OSError:
            target.unlink(missing_ok=True)
            raise
    try:
        with (root / 'data' / csv_name).open('a+', newline='') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            stream.seek(0)
            header = next(csv.reader(stream), None)
            if header is not None and header != fields:
                raise ValueError(f'Unexpected schema in {csv_name}')
            stream.seek(0, 2)
            offset = stream.tell()
            try:
                writer = csv.DictWriter(stream, fieldnames=fields)
                if header is None:
                    writer.writeheader()
                writer.writerow(row)
                stream.flush()
            except Exception:
                stream.seek(offset)
                stream.truncate()
                raise
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return row
