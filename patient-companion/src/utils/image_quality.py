"""Local frontal-face detection and face-region focus quality."""
import cv2


def load_detector():
    detector = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
    if detector.empty():
        raise RuntimeError('Bundled OpenCV face detector is unavailable')
    return detector


def assess(frame, detector, threshold=100.0):
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    boxes = detector.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60))
    if len(boxes) != 1:
        return boxes, 0.0, 'Exactly one detectable face required'
    x, y, w, h = boxes[0]
    score = float(cv2.Laplacian(gray[y:y+h, x:x+w], cv2.CV_64F).var())
    return boxes, score, '' if score >= threshold else 'Rejected: face is blurry'
