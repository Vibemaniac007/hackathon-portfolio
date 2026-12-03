"""Follow one confirmed patient across frames; keep the latest two in RAM; report lost/reacquired events.

Pure logic (no camera or window) so it can be unit-tested. Templates stay in memory only.
"""
from collections import deque
from dataclasses import dataclass, field
import numpy as np
from src.recognition.engine import match


@dataclass
class Target:
    patient_id: str
    alias: str
    template: np.ndarray
    registered: bool = True  # False for a live-enrolled guest from the tracker prototype
    trail: deque = field(default_factory=lambda: deque(maxlen=40))
    last_seen: float = None
    lost: bool = False


class TargetTracker:
    def __init__(self, identities=(), templates=(), threshold=.363, margin=.05, lost_after=2.0):
        self.identities, self.templates = list(identities), np.asarray(templates)
        self.threshold, self.margin, self.lost_after = threshold, margin, lost_after
        self.recent = deque(maxlen=2)  # challenge: retain the latest two patients
        self.active = None

    def follow(self, target, now):
        target.last_seen, target.lost = now, False
        self.recent = deque([t for t in self.recent if t.patient_id != target.patient_id], maxlen=2)
        self.recent.append(target)
        self.active = target

    def release(self):
        self.active = None

    def _is(self, target, feature):
        """Score of a face against a target, or None if the face is not that person."""
        score = float(np.dot(target.template, feature))
        if score < self.threshold:
            return None
        if target.registered and len(self.identities) > 1:
            # Must also be this patient's best gallery match by the recognition margin.
            if match(feature, self.identities, self.templates, self.threshold, self.margin)['prediction'] != target.patient_id:
                return None
        return score

    def update(self, faces, features, now):
        """Label every face and return (labels, events). Labels: (role, patient_id or '', score)."""
        labels = [('other', '', None)] * len(faces)
        events = []
        for target in self.recent:
            scored = [(i, s) for i, f in enumerate(features) if f is not None and labels[i][0] == 'other'
                      for s in [self._is(target, f)] if s is not None]
            if not scored:
                continue
            index, score = max(scored, key=lambda item: item[1])
            labels[index] = ('target' if target is self.active else 'previous', target.patient_id, score)
            if target is self.active:
                x, y, w, h = np.asarray(faces[index][:4], dtype=float)
                target.trail.append((int(x + w / 2), int(y + h / 2)))
                if target.lost:
                    events.append(('patient_reacquired', target.patient_id))
                target.last_seen, target.lost = now, False
        target = self.active
        if target and not target.lost and target.last_seen is not None and now - target.last_seen > self.lost_after:
            target.lost = True
            events.append(('patient_lost', target.patient_id))
        return labels, events


def guidance(face, frame_width, frame_height):
    """Display-only hint from the target's position and apparent size; never a motion command."""
    x, _, w, h = np.asarray(face[:4], dtype=float)
    offset = (x + w / 2) / frame_width - .5
    side = 'LEFT' if offset < -.15 else 'RIGHT' if offset > .15 else 'CENTER'
    size = h / frame_height
    distance = 'FAR' if size < .12 else 'CLOSE' if size > .35 else 'OK'
    return side, distance
