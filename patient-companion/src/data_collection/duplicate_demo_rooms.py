"""Explicitly duplicate CT_01 for UI demos; never independent validation data."""
import csv
import fcntl
import hashlib
import json
import shutil
from uuid import uuid4
from src.utils.file_manager import ROOT, timestamp


def main():
    metadata = ROOT / 'data/room_images.csv'
    manifest = ROOT / 'data/ct_demo_duplicates.json'
    if manifest.exists():
        print('Demo duplicates already recorded; nothing changed.')
        return
    created = []
    with metadata.open('r+', newline='') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        original = f.read()
        reader = csv.DictReader(original.splitlines())
        fields, rows = reader.fieldnames, list(reader)
        sources = [r for r in rows if r['room_id'] == 'CT_01']
        if not sources:
            raise ValueError('No CT_01 images to duplicate')
        if any(r['room_id'] in ('CT_02', 'CT_03') for r in rows):
            raise ValueError('Destination room metadata is not empty; refusing to mix datasets')
        for room in ('CT_02', 'CT_03'):
            if list((ROOT / 'data/ct_rooms' / room).rglob('*.png')):
                raise ValueError(f'{room} already contains images')
        backup = ROOT / 'data/room_images.before_demo_duplicates.csv'
        with backup.open('x') as b:
            b.write(original)
        provenance = []
        try:
            for room in ('CT_02', 'CT_03'):
                for source in sources:
                    row = dict(source, room_id=room, image_id=uuid4().hex)
                    row['image_path'] = f'data/ct_rooms/{room}/{row["label"]}/{row["image_id"]}.png'
                    src, dest = ROOT / source['image_path'], ROOT / row['image_path']
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with src.open('rb') as inp, dest.open('xb') as out:
                        created.append(dest)
                        shutil.copyfileobj(inp, out)
                    rows.append(row)
                    provenance.append(dict(image_id=row['image_id'], image_path=row['image_path'],
                                           source_image_id=source['image_id'], source_image_path=source['image_path'],
                                           sha256=hashlib.sha256(dest.read_bytes()).hexdigest()))
            with manifest.open('x') as out:
                created.append(manifest)
                json.dump(dict(demo_duplicates=True, created_at=timestamp(),
                               warning='CT_02 and CT_03 are copies of CT_01, not new rooms or independent evaluation samples. Keep duplicates in the same data split.',
                               copies=provenance), out, indent=2)
            f.seek(0)
            writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader(); writer.writerows(rows)
            f.truncate(); f.flush()
        except Exception:
            for path in created:
                path.unlink(missing_ok=True)
            f.seek(0); f.write(original); f.truncate(); f.flush()
            raise
    print(f'Created {len(provenance)} demo copies; provenance: {manifest.relative_to(ROOT)}')

if __name__ == '__main__':
    main()
