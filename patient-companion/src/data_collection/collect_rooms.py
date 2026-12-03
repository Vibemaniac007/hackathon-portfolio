"""Collect staged CT-room labels; these never authorize a clinical scan."""
import argparse
from src.data_collection.common import camera_options, capture_loop
from src.utils.file_manager import ROOT, ROOMS, ROOM_FIELDS, initialize, save_image

DEVIATIONS = ('unexpected_object', 'person_present', 'equipment_misplaced', 'preparation_incomplete', 'other')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    camera_options(p)
    p.add_argument('--room-id', choices=ROOMS, required=True)
    p.add_argument('--label', choices=['ready', 'not_ready'], required=True)
    p.add_argument('--deviation-type', choices=DEVIATIONS)
    p.add_argument('--viewpoint', choices=['front', 'left', 'right', 'other'], required=True)
    a = p.parse_args()
    if a.width <= 0 or a.height <= 0 or a.camera_index < 0:
        p.error('Use positive dimensions and a nonnegative camera index')
    if (a.label == 'not_ready') != bool(a.deviation_type):
        p.error('not_ready requires --deviation-type; ready must omit it')
    print('Staged scenes only. Keep viewpoint fixed. No nonparticipants or changing-room interiors.')
    if a.deviation_type == 'person_present':
        if input('Confirm only consenting team members are in the scene; type YES: ') != 'YES':
            return 1
    initialize()

    def process(frame):
        def save():
            h, w = frame.shape[:2]
            row = save_image(frame, f'data/ct_rooms/{a.room_id}/{a.label}',
                             dict(room_id=a.room_id, label=a.label, deviation_type=a.deviation_type or '',
                                  viewpoint=a.viewpoint, width=w, height=h, camera_index=a.camera_index),
                             ROOM_FIELDS, 'room_images.csv')
            return 'Saved ' + row['image_id']
        return frame, f'{a.room_id} | {a.label} | {a.viewpoint}', save
    return capture_loop(a, process)

if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, EOFError) as exc:
        raise SystemExit(f'Collection could not start: {exc}')
