import unittest
import numpy as np
from src.tracking.target_tracker import Target, TargetTracker, guidance


def unit(*values):
    v = np.zeros(8, dtype=np.float32)
    v[:len(values)] = values
    return v / np.linalg.norm(v)


A, B, C = unit(1), unit(0, 1), unit(0, 0, 1)
FACE_LEFT, FACE_RIGHT = [100, 100, 200, 200], [1500, 100, 200, 200]


class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.tracker = TargetTracker(['P001', 'P002', 'P003'], [A, B, C], lost_after=2.0)
        self.tracker.follow(Target('P001', 'Patient A', A), now=0)

    def test_target_among_others(self):
        labels, events = self.tracker.update([FACE_LEFT, FACE_RIGHT], [B, A], now=.1)
        self.assertEqual(labels[0][0], 'other')
        self.assertEqual(labels[1][:2], ('target', 'P001'))
        self.assertEqual(events, [])
        self.assertEqual(list(self.tracker.active.trail), [(1600, 200)])

    def test_lost_then_reacquired_once(self):
        self.assertEqual(self.tracker.update([], [], now=1.0)[1], [])
        self.assertEqual(self.tracker.update([], [], now=2.5)[1], [('patient_lost', 'P001')])
        self.assertEqual(self.tracker.update([], [], now=3.0)[1], [])
        self.assertEqual(self.tracker.update([FACE_LEFT], [A], now=3.5)[1], [('patient_reacquired', 'P001')])

    def test_ambiguous_face_is_not_target(self):
        between = unit(1, 1)  # equally similar to P001 and P002: fails the recognition margin
        labels, _ = self.tracker.update([FACE_LEFT], [between], now=.1)
        self.assertEqual(labels[0][0], 'other')

    def test_keeps_latest_two_patients(self):
        self.tracker.follow(Target('P002', 'Patient B', B), now=1)
        self.tracker.follow(Target('P003', 'Patient C', C), now=2)
        self.assertEqual([t.patient_id for t in self.tracker.recent], ['P002', 'P003'])
        labels, _ = self.tracker.update([FACE_LEFT, FACE_RIGHT], [B, C], now=2.1)
        self.assertEqual([l[0] for l in labels], ['previous', 'target'])

    def test_guest_uses_threshold_only(self):
        guest = TargetTracker()
        guest.follow(Target('GUEST', 'Guest', A, registered=False), now=0)
        self.assertEqual(guest.update([FACE_LEFT], [A], now=.1)[0][0][0], 'target')
        self.assertEqual(guest.update([FACE_LEFT], [B], now=.2)[0][0][0], 'other')

    def test_guidance_is_descriptive(self):
        self.assertEqual(guidance([100, 500, 100, 100], 1920, 1200), ('LEFT', 'FAR'))
        self.assertEqual(guidance([860, 300, 200, 500], 1920, 1200), ('CENTER', 'CLOSE'))

if __name__ == '__main__':
    unittest.main()
