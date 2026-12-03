"""YuNet landmarks, SFace embeddings, and conservative cosine matching."""
from pathlib import Path
import cv2
import numpy as np
from src.utils.file_manager import ROOT


def normalize(vector):
    vector = np.asarray(vector, dtype=np.float32).reshape(-1)
    norm = np.linalg.norm(vector)
    if not np.isfinite(vector).all() or norm < 1e-8:
        raise ValueError('Invalid embedding')
    return vector / norm


def match(feature, identities, templates, threshold=.363, margin=.05):
    scores = np.asarray(templates) @ normalize(feature)
    order = np.argsort(scores)[::-1]
    best = int(order[0])
    score = float(scores[best])
    gap = score - float(scores[order[1]]) if len(order) > 1 else 2.0
    accepted = score >= threshold and gap >= margin
    return dict(prediction=str(identities[best]) if accepted else 'unknown',
                candidate=str(identities[best]), score=score, margin=gap)


class Engine:
    def __init__(self, model_dir=ROOT / 'models'):
        model_dir = Path(model_dir)
        detector = model_dir / 'face_detection_yunet_2023mar.onnx'
        recognizer = model_dir / 'face_recognition_sface_2021dec.onnx'
        if not detector.is_file() or not recognizer.is_file():
            raise RuntimeError('Missing local models. Run python -m src.recognition.download_models first.')
        self.detector = cv2.FaceDetectorYN.create(str(detector), '', (320, 320), .9, .3, 5000)
        self.recognizer = cv2.FaceRecognizerSF.create(str(recognizer), '')

    def detect(self, frame):
        """All faces, detected on a copy at most 960 pixels wide, in full-frame coordinates."""
        if frame is None:
            raise ValueError('Unreadable image')
        h, w = frame.shape[:2]
        scale = min(1., 960 / max(h, w))
        small = cv2.resize(frame, (round(w*scale), round(h*scale)))
        self.detector.setInputSize((small.shape[1], small.shape[0]))
        _, faces = self.detector.detect(small)
        if faces is None:
            return []
        faces = faces.copy()
        faces[:, :14:2] *= w / small.shape[1]
        faces[:, 1:14:2] *= h / small.shape[0]
        return list(faces)

    def embed(self, frame, face):
        return normalize(self.recognizer.feature(self.recognizer.alignCrop(frame, face)))

    def extract(self, frame):
        faces = self.detect(frame)
        if len(faces) != 1:
            raise ValueError(f'Expected one face; detected {len(faces)}')
        return self.embed(frame, faces[0]), faces[0]
