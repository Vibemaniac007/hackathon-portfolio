"""Enroll one consenting test person, then highlight only that face in a crowd.

Keys:
  E = enroll the highlighted centered/large face (5 frames total)
  R = reset/forget the enrolled face template
  Q or Esc = quit

Images and face templates are not written to disk. The enrolled template is kept in RAM
for this process only. Prototype only; do not use as the sole patient identity check.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
import urllib.request
from collections import deque
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent
MODEL_DIR = ROOT / "models"
MODELS = {
    "yunet": {
        "filename": "face_detection_yunet_2023mar.onnx",
        "url": "https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx?download=true",
        "min_bytes": 100_000,
    },
    "sface": {
        "filename": "face_recognition_sface_2021dec.onnx",
        "url": "https://huggingface.co/opencv/face_recognition_sface/resolve/main/face_recognition_sface_2021dec.onnx?download=true",
        "min_bytes": 1_000_000,
    },
}
ENROLL_FRAMES = 5
# Enrollment zone: central 60% of the image (20%-80% along each axis).
# Within the zone, prefer faces close to the exact center and with larger boxes.
CENTER_ZONE_X = 0.30
CENTER_ZONE_Y = 0.30
CENTER_WEIGHT = 0.55
SIZE_WEIGHT = 0.45
MIN_ENROLL_FACE_AREA_FRACTION = 0.0025


def ensure_model(name: str) -> Path:
    spec = MODELS[name]
    path = MODEL_DIR / spec["filename"]
    if path.exists() and path.stat().st_size >= spec["min_bytes"]:
        return path

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(path.suffix + ".part")
    print(f"Downloading {path.name} from the OpenCV Zoo model repository...")
    request = urllib.request.Request(
        spec["url"], headers={"User-Agent": "Mozilla/5.0 face-tracker-mvp"}
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response, partial.open("wb") as out:
            shutil.copyfileobj(response, out)
        if partial.stat().st_size < spec["min_bytes"]:
            raise RuntimeError(
                f"Downloaded model is unexpectedly small ({partial.stat().st_size} bytes). "
                "The download may have returned an HTML page instead of the model."
            )
        partial.replace(path)
        print(f"Saved model: {path}")
        return path
    except Exception:
        partial.unlink(missing_ok=True)
        raise


def normalized_feature(recognizer, frame: np.ndarray, face: np.ndarray) -> Optional[np.ndarray]:
    """Return a unit-normalized SFace embedding, or None if alignment fails."""
    try:
        aligned = recognizer.alignCrop(frame, face.astype(np.float32))
        feature = np.asarray(recognizer.feature(aligned), dtype=np.float32).reshape(-1)
        norm = float(np.linalg.norm(feature))
        if not np.isfinite(norm) or norm <= 1e-12:
            return None
        return feature / norm
    except cv2.error:
        return None


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    # Features are normalized before comparison.
    return float(np.dot(a, b))


def centered_face_metrics(
    face: np.ndarray, frame_width: int, frame_height: int
) -> tuple[bool, float, int]:
    """Return (eligible, center_score, bbox_area) for enrollment selection.

    The face center must be in the central 60% of the frame on both axes.
    center_score is 1 at the exact center and 0 at the edge of this zone.
    """
    x, y, w, h = face[:4].astype(int)
    if w <= 0 or h <= 0 or frame_width <= 0 or frame_height <= 0:
        return False, 0.0, 0

    face_cx = x + w / 2.0
    face_cy = y + h / 2.0
    offset_x = abs(face_cx - frame_width / 2.0) / (frame_width * CENTER_ZONE_X)
    offset_y = abs(face_cy - frame_height / 2.0) / (frame_height * CENTER_ZONE_Y)
    edge_offset = max(offset_x, offset_y)
    area = int(w * h)
    minimum_area = int(frame_width * frame_height * MIN_ENROLL_FACE_AREA_FRACTION)
    return edge_offset <= 1.0 and area >= minimum_area, max(0.0, 1.0 - edge_offset), area


def select_enrollment_candidate(
    faces: list[np.ndarray],
    features: list[Optional[np.ndarray]],
    frame_width: int,
    frame_height: int,
    reference_feature: Optional[np.ndarray] = None,
    reference_area: Optional[int] = None,
    similarity_threshold: float = 0.363,
) -> Optional[int]:
    """Choose the face to enroll: centered and large, then lock across frames.

    First frame: rank eligible faces by center proximity and bounding-box size.
    Later enrollment frames: only accept a face that resembles the initially
    selected face, remains in the center zone, and has not become dramatically
    smaller. This helps prevent accidentally switching to another person.
    """
    eligible: list[tuple[int, float, int, np.ndarray]] = []
    for index, (face, feature) in enumerate(zip(faces, features)):
        inside, center_score, area = centered_face_metrics(face, frame_width, frame_height)
        if not inside or feature is None:
            continue
        if reference_area is not None and area < reference_area * 0.30:
            continue
        eligible.append((index, center_score, area, feature))

    if not eligible:
        return None

    if reference_feature is not None:
        matched: list[tuple[int, float]] = []
        for index, center_score, _area, feature in eligible:
            similarity = cosine_similarity(reference_feature, feature)
            if similarity >= similarity_threshold:
                matched.append((index, 0.90 * similarity + 0.10 * center_score))
        if not matched:
            return None
        return max(matched, key=lambda item: item[1])[0]

    largest_area = max(item[2] for item in eligible)
    ranked: list[tuple[int, float]] = []
    for index, center_score, area, _feature in eligible:
        size_score = float(np.sqrt(area / largest_area))
        rank = CENTER_WEIGHT * center_score + SIZE_WEIGHT * size_score
        ranked.append((index, rank))
    return max(ranked, key=lambda item: item[1])[0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera-index", type=int, default=0, help="OpenCV camera index (default: 0)")
    parser.add_argument("--width", type=int, default=1280, help="Requested camera width")
    parser.add_argument("--height", type=int, default=720, help="Requested camera height")
    parser.add_argument(
        "--threshold", type=float, default=0.363,
        help="Starting cosine-similarity threshold; calibrate with your camera and lighting (default: 0.363)",
    )
    parser.add_argument("--enroll-frames", type=int, default=ENROLL_FRAMES,
                        help="Number of single-face frames averaged during enrollment")
    args = parser.parse_args()

    if args.camera_index < 0 or args.width <= 0 or args.height <= 0:
        parser.error("Camera index must be >= 0 and dimensions must be positive")
    if not 0.0 < args.threshold < 1.0:
        parser.error("--threshold must be between 0 and 1")
    if args.enroll_frames < 1:
        parser.error("--enroll-frames must be at least 1")

    try:
        yunet_path = ensure_model("yunet")
        sface_path = ensure_model("sface")
    except Exception as exc:
        print(f"Could not download/load the face models: {exc}", file=sys.stderr)
        print("Check your internet connection and try running the script again.", file=sys.stderr)
        return 2

    if not hasattr(cv2, "FaceDetectorYN") or not hasattr(cv2, "FaceRecognizerSF"):
        print("Your OpenCV build lacks FaceDetectorYN/FaceRecognizerSF. Install requirements.txt.", file=sys.stderr)
        return 2

    detector = cv2.FaceDetectorYN.create(
        str(yunet_path), "", (args.width, args.height), 0.8, 0.3, 5000
    )
    recognizer = cv2.FaceRecognizerSF.create(str(sface_path), "")

    camera = cv2.VideoCapture(args.camera_index, cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY)
    if not camera.isOpened():
        camera.release()
        camera = cv2.VideoCapture(args.camera_index)
    if not camera.isOpened():
        print(
            f"Cannot open camera index {args.camera_index}. Close other camera apps, check USB, "
            "then try another --camera-index (for example 1).",
            file=sys.stderr,
        )
        return 1

    camera.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
    camera.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)

    target_template: Optional[np.ndarray] = None
    enrolling = False
    enroll_vectors: list[np.ndarray] = []
    enrollment_reference: Optional[np.ndarray] = None
    enrollment_reference_area: Optional[int] = None
    enroll_goal = args.enroll_frames
    status = "Put intended person near the center and closer to camera, then press E."
    target_trace: deque[tuple[int, int]] = deque(maxlen=40)
    last_target_time: Optional[float] = None
    frame_size: Optional[tuple[int, int]] = None

    print("\nFace tracker started.")
    print("Put intended person near the frame center and closer to camera, then press E.")
    print("If several faces are visible, the centered face with the larger box is preferred.")
    print("Then invite other consenting test volunteers into view to test matching.")
    print("Keys: E=enroll, R=forget/reset, Q/Esc=quit. No image/template is saved to disk.\n")

    try:
        while True:
            ok, frame = camera.read()
            if not ok or frame is None:
                print("Camera stopped returning frames.", file=sys.stderr)
                return 1
            height, width = frame.shape[:2]
            if frame_size != (width, height):
                detector.setInputSize((width, height))
                frame_size = (width, height)

            _, faces = detector.detect(frame)
            face_rows = [] if faces is None else [np.asarray(face, dtype=np.float32) for face in faces]

            features: list[Optional[np.ndarray]] = [
                normalized_feature(recognizer, frame, face) for face in face_rows
            ]
            now = time.time()
            target_index: Optional[int] = None
            target_score: Optional[float] = None

            # Before enrollment, highlight the best centered/large face. During
            # enrollment, lock to the same person by comparing to the first frame.
            candidate_index = select_enrollment_candidate(
                face_rows,
                features,
                width,
                height,
                reference_feature=enrollment_reference if enrolling else None,
                reference_area=enrollment_reference_area if enrolling else None,
                similarity_threshold=args.threshold,
            )

            if enrolling:
                if candidate_index is None or features[candidate_index] is None:
                    enrolling = False
                    enroll_vectors.clear()
                    enrollment_reference = None
                    enrollment_reference_area = None
                    status = (
                        "Enrollment cancelled: keep the selected person centered, close, "
                        "and clearly visible. Press E to retry."
                    )
                else:
                    enroll_vectors.append(features[candidate_index])
                    if len(enroll_vectors) >= enroll_goal:
                        mean_feature = np.mean(np.stack(enroll_vectors), axis=0).astype(np.float32)
                        norm = float(np.linalg.norm(mean_feature))
                        if norm > 1e-12:
                            target_template = mean_feature / norm
                            status = "Target enrolled in RAM. Looking for that person only."
                        else:
                            status = "Enrollment failed; press E to try again."
                            target_template = None
                        enrolling = False
                        enroll_vectors.clear()
                        enrollment_reference = None
                        enrollment_reference_area = None
                    else:
                        status = (
                            f"Enrolling selected person: frame {len(enroll_vectors)}/{enroll_goal}. "
                            "Keep them centered, close, and clearly visible."
                        )
            elif target_template is None:
                if not face_rows:
                    status = "No face detected. Stand in the center, closer to the camera."
                elif candidate_index is not None:
                    _inside, _center_score, area = centered_face_metrics(
                        face_rows[candidate_index], width, height
                    )
                    status = f"Candidate selected: center + larger face box ({area}px). Press E to enroll."
                else:
                    status = "No suitable candidate: move a face into the central 60% and closer to camera."

            # Only the best-scoring face is marked TARGET in each frame.
            if target_template is not None and not enrolling and face_rows:
                scored: list[tuple[int, float]] = []
                for index, feature in enumerate(features):
                    if feature is not None:
                        scored.append((index, cosine_similarity(target_template, feature)))
                if scored:
                    best_index, best_score = max(scored, key=lambda item: item[1])
                    if best_score >= args.threshold:
                        target_index, target_score = best_index, best_score
                        last_target_time = now
                        x, y, w, h = face_rows[best_index][:4].astype(int)
                        target_trace.append((x + w // 2, y + h // 2))
                        status = f"TARGET FOUND — similarity {best_score:.3f}"
                    else:
                        status = f"Target not confidently matched (best similarity {best_score:.3f})."

            # Show the central 60% zone as a visual guide for enrollment.
            zone_tl = (int(width * (0.5 - CENTER_ZONE_X)), int(height * (0.5 - CENTER_ZONE_Y)))
            zone_br = (int(width * (0.5 + CENTER_ZONE_X)), int(height * (0.5 + CENTER_ZONE_Y)))
            cv2.rectangle(frame, zone_tl, zone_br, (0, 165, 255), 1)
            cv2.putText(
                frame, "ENROLLMENT CENTER ZONE", (zone_tl[0] + 6, zone_tl[1] + 22),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 165, 255), 1
            )

            # During enrollment, only the originally selected matching face
            # contributes to the template. Other people are marked NOT SELECTED.
            for index, face in enumerate(face_rows):
                x, y, w, h = face[:4].astype(int)
                if enrolling:
                    if index == candidate_index:
                        color = (0, 200, 255)
                        label = f"ENROLLING {len(enroll_vectors)}/{enroll_goal}"
                    else:
                        color = (110, 110, 110)
                        label = "NOT SELECTED"
                elif index == target_index:
                    color = (0, 220, 0)
                    label = f"TARGET {target_score:.3f}" if target_score is not None else "TARGET"
                elif target_template is None and index == candidate_index:
                    color = (0, 200, 255)
                    label = "ENROLL CANDIDATE - PRESS E"
                elif target_template is None:
                    color = (150, 150, 150)
                    label = "NOT SELECTED"
                else:
                    color = (150, 150, 150)
                    feature = features[index]
                    score = cosine_similarity(target_template, feature) if feature is not None else float("nan")
                    label = f"OTHER {score:.3f}" if np.isfinite(score) else "OTHER"
                cv2.rectangle(frame, (x, y), (x + w, y + h), color, 2)
                cv2.putText(frame, label, (x, max(24, y - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2)

            if len(target_trace) > 1:
                pts = np.asarray(target_trace, dtype=np.int32).reshape((-1, 1, 2))
                cv2.polylines(frame, [pts], False, (0, 220, 0), 2)

            if target_template is not None and target_index is None and last_target_time is not None:
                seconds_missing = now - last_target_time
                if seconds_missing > 1.5:
                    status = f"TARGET NOT IN VIEW ({seconds_missing:.1f}s)"
            elif target_template is None and not enrolling:
                if not face_rows:
                    status = "No face detected. Stand in the center, closer to the camera."
                elif candidate_index is None:
                    status = "No suitable candidate: use the central zone and move closer."

            # Status bar
            cv2.rectangle(frame, (0, 0), (width, 78), (20, 20, 20), -1)
            cv2.putText(frame, status[:120], (14, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.66, (255, 255, 255), 2)
            cv2.putText(frame, "E: enroll   R: forget   Q/Esc: quit", (14, 58), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (200, 220, 220), 1)
            cv2.imshow("Single-person face tracker - prototype", frame)
            key = cv2.waitKey(1) & 0xFF

            if key in (ord("q"), ord("Q"), 27):
                break
            elif key in (ord("r"), ord("R")):
                target_template = None
                enrolling = False
                enroll_vectors.clear()
                enrollment_reference = None
                enrollment_reference_area = None
                target_trace.clear()
                last_target_time = None
                status = "Target forgotten (RAM cleared). Center intended person, then press E."
            elif key in (ord("e"), ord("E")):
                if candidate_index is None or features[candidate_index] is None:
                    status = (
                        "Cannot enroll: put the intended face in the center zone and closer to camera, "
                        "then press E."
                    )
                else:
                    target_template = None
                    enrolling = True
                    enrollment_reference = features[candidate_index].copy()
                    face_box = face_rows[candidate_index][:4]
                    enrollment_reference_area = int(face_box[2] * face_box[3])
                    enroll_vectors = [features[candidate_index]]
                    target_trace.clear()
                    last_target_time = None
                    if enroll_goal <= 1:
                        target_template = features[candidate_index].copy()
                        enrolling = False
                        enroll_vectors.clear()
                        enrollment_reference = None
                        enrollment_reference_area = None
                        status = "Target enrolled in RAM. Looking for that person only."
                    else:
                        status = (
                            f"Enrolling selected person: frame 1/{enroll_goal}. "
                            "Keep them centered, close, and clearly visible."
                        )
    except KeyboardInterrupt:
        print("\nStopped by keyboard interrupt.")
    finally:
        camera.release()
        cv2.destroyAllWindows()
        # Avoid intentional persistence: clear our in-process reference before exit.
        target_template = None
        enrollment_reference = None
        enrollment_reference_area = None
        enroll_vectors.clear()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
