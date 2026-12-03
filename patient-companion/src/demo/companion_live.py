"""Final live demo: identify a patient, operator confirms, then track them (TARGET vs OTHER) with lost-patient alerts.

Keys: SPACE identify | C confirm | R reject | E enroll unregistered guest | N next patient | Q quit.
Nothing is saved: frames and templates stay in RAM. Guidance text is display-only; no robot is commanded.
"""
import argparse
import csv
import time
from datetime import datetime
import cv2
import numpy as np
from src.utils.file_manager import ROOT
from src.data_collection.generate_patients import consented
from src.camera.camera_manager import CameraManager
from src.camera.preview import show
from src.recognition.engine import Engine, match, normalize
from src.tracking.target_tracker import Target, TargetTracker, guidance
from tracker.track_target_face import select_enrollment_candidate, CENTER_ZONE_X, CENTER_ZONE_Y

TITLE = 'Patient Companion - live'
GREEN, YELLOW, GREY, BLUE, RED = (120, 220, 100), (70, 200, 250), (190, 190, 190), (250, 170, 90), (80, 80, 240)
ATTEMPTS = 3


def load_gallery(path):
    with np.load(path, allow_pickle=False) as g:
        return [str(i) for i in g['identities']], g['templates'], float(g['threshold']), float(g['margin'])


def aliases():
    with (ROOT / 'data/patients.csv').open(newline='') as f:
        return {r['patient_id']: r['patient_alias'] for r in csv.DictReader(f) if r['registration_status'] == 'Registered'}


def box(boxes, face, color, label):
    """Queue a face box; preview.show draws it on the resized copy."""
    x, y, w, h = np.asarray(face[:4]).astype(int)
    boxes.append((x, y, w, h, color, label))


def log(event, detail):
    print(f'{datetime.now().strftime("%H:%M:%S")} EVENT {event} {detail}', flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--camera-index', type=int, required=True)
    p.add_argument('--backend', choices=['auto', 'avfoundation', 'default'], default='auto')
    p.add_argument('--width', type=int, default=1920)
    p.add_argument('--height', type=int, default=1200)
    p.add_argument('--lost-after', type=float, default=2.0, help='Seconds without the target before PATIENT LOST')
    a = p.parse_args()
    runs = sorted((ROOT / 'data/recognition').glob('*/gallery.npz'))
    if not runs:
        p.exit(1, 'No gallery. Run python -m src.recognition.evaluate first.\n')
    identities, templates, threshold, margin = load_gallery(runs[-1])
    names = aliases()
    if not all(consented(ROOT, i) for i in identities):
        p.exit(1, 'Gallery contains an identity without consent evidence.\n')
    print('Consenting team volunteers only. No frames or templates are saved; no liveness check.')
    if input('Confirm everyone in view consents to live recognition and tracking; type YES: ') != 'YES':
        return 1
    engine = Engine()
    tracker = TargetTracker(identities, templates, threshold, margin, a.lost_after)
    cam = CameraManager(a.camera_index, a.backend)
    mode, attempts, candidate, note = 'identify', ATTEMPTS, None, 'Patient alone in view, then SPACE'
    guest_vectors, guest_ref, guest_area = [], None, None
    start, frames = time.perf_counter(), 0
    try:
        if not cam.open(a.width, a.height):
            return 1
        while True:
            frame = cam.read()
            if frame is None:
                print('Camera disconnected')
                return 1
            now = time.monotonic()
            frames += 1
            fh, fw = frame.shape[:2]
            faces = engine.detect(frame)
            features = []
            for face in faces:
                try:
                    features.append(engine.embed(frame, face))
                except (cv2.error, ValueError):
                    features.append(None)
            display = frame.copy()
            boxes = []
            labels, events = tracker.update(faces, features, now)
            for event, pid in events:
                log(event, pid)
                note = f'{pid} LOST - stop and wait / ask staff' if event == 'patient_lost' else f'{pid} reacquired'

            if mode == 'guest':
                pick = select_enrollment_candidate(faces, features, fw, fh, guest_ref, guest_area, threshold)
                if pick is None:
                    mode, note = 'identify', 'Guest enrollment cancelled: one centered, close face. E to retry'
                else:
                    guest_vectors.append(features[pick])
                    box(boxes, faces[pick], YELLOW, f'ENROLLING {len(guest_vectors)}/5')
                    if len(guest_vectors) >= 5:
                        guest = Target('GUEST', 'Guest (not registered)', normalize(np.mean(guest_vectors, axis=0)), registered=False)
                        tracker.follow(guest, now)
                        mode, note = 'track', 'Tracking GUEST (not registered, not identified)'
                        log('tracking_started', 'GUEST')
                zone = (int(fw * (.5 - CENTER_ZONE_X)), int(fh * (.5 - CENTER_ZONE_Y)), int(fw * (.5 + CENTER_ZONE_X)), int(fh * (.5 + CENTER_ZONE_Y)))
                cv2.rectangle(display, zone[:2], zone[2:], YELLOW, 2, cv2.LINE_AA)
            else:
                for i, face in enumerate(faces):
                    role, pid, score = labels[i]
                    if role == 'target':
                        box(boxes, face, GREEN, f'TARGET {pid} {tracker.active.alias} {score:.2f}')
                    elif role == 'previous':
                        box(boxes, face, BLUE, f'PREVIOUS {pid} {score:.2f}')
                    elif mode == 'candidate' and len(faces) == 1:
                        box(boxes, face, YELLOW, f'{candidate["candidate"]} {names[candidate["candidate"]]}? C confirm / R reject')
                    else:
                        box(boxes, face, GREY, 'OTHER' if tracker.active else 'face')

            active = tracker.active
            if active and len(active.trail) > 1:
                cv2.polylines(display, [np.asarray(active.trail, np.int32).reshape(-1, 1, 2)], False, GREEN, 3, cv2.LINE_AA)
            if active and active.lost:
                cv2.rectangle(display, (0, 0), (fw - 1, fh - 1), RED, 24)
            hint = ''
            if active:
                target_faces = [faces[i] for i, l in enumerate(labels) if l[0] == 'target']
                if target_faces:
                    side, distance = guidance(target_faces[0], fw, fh)
                    hint = f'Guidance (display only): patient {side}, distance {distance}'
                else:
                    hint = f'Target not in view {now - active.last_seen:.1f}s' + (' - PATIENT LOST' if active.lost else '')
            fps = frames / max(time.perf_counter() - start, .001)
            header = (f'{mode.upper()}   {fw}x{fh}   {fps:.0f} fps   {len(faces)} face{"s" * (len(faces) != 1)}'
                      + (f'   tracking {active.patient_id}' if active else f'   {attempts} attempts left'))
            recent = ', '.join(t.patient_id for t in tracker.recent)
            accent = RED if active and active.lost else GREEN if mode == 'track' else YELLOW if mode in ('candidate', 'guest') else GREY
            key = show(display, f'{header}\n{note}\n{hint}\nRecent (RAM): {recent or "-"}\n'
                                'SPACE identify  C confirm  R reject  E guest  N next  Q quit', TITLE, boxes, accent)

            if key in (ord('q'), ord('Q')):
                return 0
            if key in (ord('n'), ord('N')):
                tracker.release()
                mode, attempts, candidate, note = 'identify', ATTEMPTS, None, 'Next patient: alone in view, then SPACE'
                log('tracking_released', recent)
            elif key == 32 and mode == 'identify' and not tracker.active:
                if attempts <= 0:
                    note = 'BLOCKED after 3 attempts - staff assistance. N to reset'
                elif len(faces) != 1 or features[0] is None:
                    attempts -= 1
                    note = f'UNKNOWN: need exactly one face (saw {len(faces)}). {attempts} attempts left'
                else:
                    result = match(features[0], identities, templates, threshold, margin)
                    if result['prediction'] == 'unknown' or result['prediction'] not in names:
                        attempts -= 1
                        note = f'UNKNOWN (score {result["score"]:.2f}, gap {result["margin"]:.2f}). {attempts} attempts left'
                    else:
                        candidate, mode = result, 'candidate'
                        note = f'Candidate {result["prediction"]} {names[result["prediction"]]} ({result["score"]:.2f}). Check ID, then C or R'
            elif key in (ord('c'), ord('C')) and mode == 'candidate':
                pid = candidate['prediction']
                tracker.follow(Target(pid, names[pid], templates[identities.index(pid)]), now)
                mode, note = 'track', f'CONFIRMED {pid} by operator (not a scan authorization). Tracking.'
                log('identity_confirmed', pid)
            elif key in (ord('r'), ord('R')) and mode == 'candidate':
                attempts -= 1
                mode, candidate = 'identify', None
                note = f'Rejected by operator. {attempts} attempts left' if attempts else 'BLOCKED after 3 attempts - staff assistance. N to reset'
            elif key in (ord('e'), ord('E')) and mode == 'identify' and not tracker.active:
                pick = select_enrollment_candidate(faces, features, fw, fh, similarity_threshold=threshold)
                if pick is None:
                    note = 'Guest enrollment needs one centered, close face'
                else:
                    mode, guest_vectors, guest_ref = 'guest', [features[pick]], features[pick]
                    guest_area = int(faces[pick][2] * faces[pick][3])
    except (OSError, ValueError, RuntimeError, cv2.error) as exc:
        print('Stopped:', exc)
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        cam.release()
        cv2.destroyAllWindows()
        tracker.recent.clear()
        tracker.release()

if __name__ == '__main__':
    raise SystemExit(main())
