"""Camera workers for the Companion Console: register a face at reception, then follow it.

Frames and face templates stay in RAM. The tracker keeps the latest two patients (challenge limit).
Each worker owns one camera; roles say what its frames are used for ('front' registers, 'rear' follows).
"""
import resource
import subprocess
import threading
import time
import cv2
import numpy as np
from src.camera.camera_manager import CameraManager
from src.camera import preview
from src.recognition.engine import Engine, match, normalize
from src.tracking.target_tracker import Target, TargetTracker, guidance
from tracker.track_target_face import select_enrollment_candidate

ENROLL_FRAMES = 5
MATCH_FRAMES = 3  # consecutive gallery matches before the selected patient counts as identified
GREEN, AMBER, GREY, RED = (120, 200, 60), (40, 170, 245), (200, 200, 200), (80, 80, 235)
SLOW_MS = 250


def total_memory_mb():
    try:
        return int(subprocess.run(['sysctl', '-n', 'hw.memsize'], capture_output=True, text=True, timeout=2).stdout) // 2**20
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


class Vision:
    """Shared recognition state; workers call analyse() with the console lock held."""

    def __init__(self, escort, lock, gallery=None, lost_after=2.0):
        self.escort, self.lock = escort, lock
        identities, templates, threshold, margin = gallery or ([], np.zeros((0, 128)), .363, .05)
        self.gallery = dict(zip(identities, templates))
        self.ids, self.templates, self.margin = list(identities), np.asarray(templates), margin
        self.threshold = threshold
        self.streak = []
        self.tracker = TargetTracker([], [], threshold, margin, lost_after)
        self.engine = Engine()
        self.samples, self.reference, self.reference_area = [], None, None
        self.similarity, self.position, self.distance, self.in_view = None, None, None, False
        self.timings, self.slow = [], 0
        self.last_frame = None  # monotonic time of the last analysed frame (watchdog for a stopped feed)
        self.memory_total = total_memory_mb()

    def forget(self, patient_id):
        self.tracker.recent = type(self.tracker.recent)((t for t in self.tracker.recent if t.patient_id != patient_id), maxlen=2)
        self.tracker.release()

    def delete_faces(self):
        self.tracker.recent.clear()
        self.tracker.release()
        self.samples, self.reference, self.reference_area = [], None, None
        self.similarity, self.streak = None, []

    def _register(self, faces, features, w, h, boxes):
        pick = select_enrollment_candidate(faces, features, w, h, self.reference, self.reference_area, self.threshold)
        if pick is None:
            return
        if self.reference is None:
            self.reference, self.reference_area = features[pick], int(faces[pick][2] * faces[pick][3])
        self.samples.append(features[pick])
        x, y, fw, fh = np.asarray(faces[pick][:4]).astype(int)
        boxes.append((x, y, fw, fh, AMBER, f'Registering {len(self.samples)}/{ENROLL_FRAMES}'))
        if len(self.samples) < ENROLL_FRAMES:
            return
        template = normalize(np.mean(self.samples, axis=0))
        p = self.escort.patient
        stored = self.gallery.get(p['patient_id'])
        score = None if stored is None else float(np.dot(template, stored))
        target = Target(p['patient_id'], p['name'], template, registered=False)
        self.tracker.follow(target, time.monotonic())
        self.tracker.release()  # follow only after staff confirm
        self.samples, self.reference, self.reference_area = [], None, None
        self.escort.enrolled(score, score is not None and score >= self.threshold)

    def _identify(self, faces, features, w, h, boxes):
        """Match the centred face against the whole gallery; start only on the selected patient."""
        pick = select_enrollment_candidate(faces, features, w, h)
        for i, face in enumerate(faces):
            if i != pick:
                x, y, fw, fh = np.asarray(face[:4]).astype(int)
                boxes.append((x, y, fw, fh, GREY, ''))
        if pick is None or not self.ids:
            self.streak = []
            return
        x, y, fw, fh = np.asarray(faces[pick][:4]).astype(int)
        result = match(features[pick], self.ids, self.templates, self.threshold, self.margin)
        target = self.escort.patient['patient_id']
        names = self.escort.patients
        if result['prediction'] != target:
            self.streak = []
            found = result['prediction'] if result['prediction'] != 'unknown' else None
            self.escort.detect(found, result['score'])
            label = (f'{found} {names.get(found, {}).get("patient_alias", "")} - not {self.escort.patient["name"]}'
                     if found else f'Unknown {result["score"]:.2f}')
            boxes.append((x, y, fw, fh, RED if found else GREY, label))
            return
        self.streak.append((features[pick], result['score']))
        boxes.append((x, y, fw, fh, GREEN, f'{target} {self.escort.patient["name"]} {result["score"]:.2f}  {len(self.streak)}/{MATCH_FRAMES}'))
        if len(self.streak) < MATCH_FRAMES:
            return
        template = normalize(np.mean([f for f, _ in self.streak], axis=0))
        score = float(np.mean([s for _, s in self.streak]))
        self.streak = []
        self.forget(target)
        self.tracker.follow(Target(target, self.escort.patient['name'], template, registered=False), time.monotonic())
        self.tracker.release()
        self.escort.identified(score)

    def _track(self, faces, features, w, h, boxes, now):
        labels, events = self.tracker.update(faces, features, now)
        best = None
        for i, (role, pid, score) in enumerate(labels):
            x, y, fw, fh = np.asarray(faces[i][:4]).astype(int)
            if role == 'target':
                best = (faces[i], score)
                boxes.append((x, y, fw, fh, GREEN, f'{self.tracker.active.alias}  {score:.2f}'))
            else:
                boxes.append((x, y, fw, fh, GREY, 'Other'))
        self.in_view = best is not None
        if best:
            self.similarity = round(best[1], 3)
            self.position, self.distance = guidance(best[0], w, h)
        else:
            scores = [float(np.dot(self.tracker.active.template, f)) for f in features if f is not None]
            self.similarity = round(max(scores), 3) if scores else 0.0
            self.position = self.distance = None
        for event, _ in events:
            if event == 'patient_lost':
                self.escort.lost('similarity_low' if faces else 'not_in_view')
        if best and self.escort.state == 'PATIENT_LOST_ALERT':
            self.escort.reacquired()  # also covers a loss raised by the stopped-feed watchdog

    def analyse(self, frame, roles):
        """Detect, register or track; return boxes to draw. Called with self.lock held."""
        t = time.perf_counter()
        self.last_frame = time.monotonic()
        faces = self.engine.detect(frame)
        features = []
        for face in faces:
            try:
                features.append(self.engine.embed(frame, face))
            except (cv2.error, ValueError):
                features.append(None)
        elapsed = (time.perf_counter() - t) * 1000
        self.timings = (self.timings + [elapsed])[-50:]
        self.slow += elapsed > SLOW_MS
        h, w = frame.shape[:2]
        boxes, state, now = [], self.escort.state, time.monotonic()
        if state == 'IDENTIFYING' and 'front' in roles:
            self._identify(faces, features, w, h, boxes)
        elif state == 'REGISTERING' and 'front' in roles:
            self._register(faces, features, w, h, boxes)
        elif state in ('GUIDING_ACTIVE', 'PATIENT_LOST_ALERT') and 'rear' in roles and self.escort.tracking:
            p = self.escort.patient
            if self.tracker.active is None:
                stored = next((t for t in self.tracker.recent if t.patient_id == p['patient_id']), None)
                if stored is None:
                    return boxes
                self.tracker.follow(stored, now)
            self._track(faces, features, w, h, boxes, now)
        else:
            self.tracker.release()  # paused (changing room, etc.): resume with a fresh lost timer
            for face in faces:
                x, y, fw, fh = np.asarray(face[:4]).astype(int)
                boxes.append((x, y, fw, fh, GREY, ''))
        return boxes

    def metrics(self):
        timings = self.timings or [0.0]
        return dict(faces_stored=len(self.tracker.recent), faces_capacity=self.tracker.recent.maxlen,
                    memory_mb=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20, 1),
                    memory_total_mb=self.memory_total, inference_ms=round(sum(timings) / len(timings), 1),
                    inference_max_ms=round(max(timings), 1), slow_cycles=self.slow, similarity=self.similarity,
                    threshold=self.threshold, position=self.position, distance=self.distance, in_view=self.in_view,
                    registering=len(self.samples), register_target=ENROLL_FRAMES,
                    matching=len(self.streak), match_target=MATCH_FRAMES)


class RemoteCamera:
    """Frames posted by a browser (the patient screen's own camera) instead of a local camera."""
    MAX_BYTES, MAX_PIXELS = 2 * 1024 * 1024, 4_000_000

    def __init__(self, vision, roles=('front', 'rear')):
        self.vision, self.roles = vision, set(roles)
        self.jpeg, self.frame_id, self.fps, self.resolution, self.last = None, 0, 0.0, None, 0.0

    def submit(self, data):
        """Analyse one JPEG; return boxes in frame pixels for the browser's own overlay."""
        if not data or len(data) > self.MAX_BYTES:
            raise ValueError('Send one JPEG of at most 2 MB')
        frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if frame is None or frame.shape[0] * frame.shape[1] > self.MAX_PIXELS:
            raise ValueError('Unreadable or oversized JPEG')
        with self.vision.lock:
            boxes = self.vision.analyse(frame, self.roles)
        self.jpeg = CameraWorker._encode(frame, boxes)
        self.frame_id += 1
        now = time.perf_counter()
        if self.last:
            self.fps = .8 * self.fps + .2 / max(now - self.last, 1e-3)
        self.last = now
        self.resolution = f'{frame.shape[1]}x{frame.shape[0]}'
        return dict(width=frame.shape[1], height=frame.shape[0],
                    boxes=[[int(x), int(y), int(w), int(h), '#%02x%02x%02x' % color[::-1], label]
                           for x, y, w, h, color, label in boxes])

    def status(self):
        live = time.perf_counter() - self.last < 2
        return dict(index='browser', roles=sorted(self.roles), live=live, fps=round(self.fps if live else 0, 1),
                    error=None if live else 'Waiting for the patient screen camera', resolution=self.resolution)


class CameraWorker(threading.Thread):
    """Read one camera, analyse each frame, keep only the latest annotated JPEG in memory."""

    def __init__(self, index, roles, vision, backend='auto', width=1280, height=720):
        super().__init__(daemon=True)
        self.index, self.roles, self.vision = index, set(roles), vision
        self.camera = CameraManager(index, backend)
        self.size = (width, height)
        self.jpeg, self.error, self.fps, self.resolution = None, None, 0.0, None
        self.frame_id = 0
        self.running = True

    def run(self):
        if not self.camera.open(*self.size):
            self.error = f'Camera {self.index} could not be opened'
            return
        last = time.perf_counter()
        try:
            while self.running:
                frame = self.camera.read()
                if frame is None:
                    self.error = f'Camera {self.index} stopped returning frames'
                    time.sleep(.5)
                    continue
                self.error = None
                with self.vision.lock:
                    boxes = self.vision.analyse(frame, self.roles)
                self.jpeg = self._encode(frame, boxes)
                self.frame_id += 1
                now = time.perf_counter()
                self.fps = .9 * self.fps + .1 / max(now - last, 1e-3)
                last = now
                self.resolution = f'{frame.shape[1]}x{frame.shape[0]}'
        finally:
            self.camera.release()

    @staticmethod
    def _encode(frame, boxes):
        h, w = frame.shape[:2]
        scale = min(1., 960 / w)
        small = cv2.resize(frame, (int(w * scale), int(h * scale)))
        ops = []
        for x, y, bw, bh, color, label in boxes:
            preview._face(small, ops, int(x * scale), int(y * scale), int(bw * scale), int(bh * scale), color, label)
        preview._flush(small, ops)
        ok, data = cv2.imencode('.jpg', small, [cv2.IMWRITE_JPEG_QUALITY, 80])
        return data.tobytes() if ok else None

    def status(self):
        return dict(index=self.index, roles=sorted(self.roles), live=self.jpeg is not None and self.error is None,
                    error=self.error, fps=round(self.fps, 1), resolution=self.resolution)
