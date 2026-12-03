import unittest
import numpy as np
from src.recognition.engine import normalize, match


class RecognitionTests(unittest.TestCase):
    def test_correct_and_unknown(self):
        templates = np.eye(3, dtype=np.float32)
        ids = ['P001', 'P002', 'P003']
        self.assertEqual(match([0, 1, 0], ids, templates)['prediction'], 'P002')
        self.assertEqual(match([-1, -1, -1], ids, templates)['prediction'], 'unknown')

    def test_ambiguous_rejected(self):
        self.assertEqual(match([1, 1], ['P001', 'P002'], np.eye(2))['prediction'], 'unknown')

    def test_invalid_embedding_rejected(self):
        for value in ([0, 0], [float('nan'), 1], [float('inf'), 0]):
            with self.assertRaises(ValueError):
                normalize(value)

    def test_threshold_and_margin(self):
        result = match([1, 0], ['P001', 'P002'], np.array([[.8, .6], [.79, .61]]))
        self.assertEqual(result['prediction'], 'unknown')
        self.assertEqual(match([1, 0], ['P001'], np.array([[1., 0.]]), threshold=1)['prediction'], 'P001')

if __name__ == '__main__':
    unittest.main()
