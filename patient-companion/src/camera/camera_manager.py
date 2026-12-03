"""Local OpenCV camera discovery and capture helpers."""

from __future__ import annotations

import logging
import platform
import re
import subprocess
from dataclasses import dataclass
from typing import Optional

import cv2

logger = logging.getLogger(__name__)


def device_names() -> list[str]:
    """Return camera names macOS reports locally; order does not match OpenCV indexes."""
    if platform.system() != "Darwin":
        return []
    try:
        output = subprocess.run(
            ["system_profiler", "SPCameraDataType"],
            capture_output=True, text=True, timeout=10, check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return re.findall(r"^ {4}(\S.*):$", output, flags=re.MULTILINE)


@dataclass(frozen=True)
class CameraInfo:
    index: int
    backend: str
    width: int
    height: int


class CameraManager:
    """Open a numeric camera index using a platform-appropriate backend."""

    def __init__(self, index: int, backend: str = "auto") -> None:
        self.index = index
        self.backend = backend
        self.capture: Optional[cv2.VideoCapture] = None
        self.active_backend = ""

    @staticmethod
    def _backend_candidates(backend: str) -> list[tuple[str, int]]:
        if backend == "avfoundation":
            avfoundation = getattr(cv2, "CAP_AVFOUNDATION", None)
            if avfoundation is None:
                raise RuntimeError("This OpenCV build does not include AVFoundation.")
            return [("AVFoundation", avfoundation)]
        if backend == "default":
            return [("default", cv2.CAP_ANY)]
        if backend != "auto":
            raise ValueError(f"Unsupported camera backend: {backend}")

        if platform.system() == "Darwin":
            avfoundation = getattr(cv2, "CAP_AVFOUNDATION", None)
            if avfoundation is not None:
                return [("AVFoundation", avfoundation), ("default", cv2.CAP_ANY)]
        return [("default", cv2.CAP_ANY)]

    def open(self, width: int = 1280, height: int = 720) -> bool:
        """Open the camera and request a capture resolution."""
        self.release()
        for backend_name, backend_flag in self._backend_candidates(self.backend):
            capture = cv2.VideoCapture(self.index, backend_flag)
            if not capture.isOpened():
                capture.release()
                continue

            capture.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
            self.capture = capture
            self.active_backend = backend_name
            logger.info("Opened camera index %d with %s", self.index, backend_name)
            return True

        logger.error(
            "Could not open camera index %d. Check the connection and macOS camera permissions.",
            self.index,
        )
        return False

    def read(self):
        """Return the next frame, or None if the camera is unavailable."""
        if self.capture is None or not self.capture.isOpened():
            return None
        success, frame = self.capture.read()
        if not success or frame is None:
            logger.warning("Camera index %d stopped returning frames", self.index)
            return None
        return frame

    def release(self) -> None:
        if self.capture is not None:
            self.capture.release()
            self.capture = None

    @classmethod
    def discover(
        cls,
        max_index: int = 10,
        backend: str = "auto",
        width: int = 1280,
        height: int = 720,
    ) -> list[CameraInfo]:
        """Probe indexes from zero up to, but not including, max_index."""
        available: list[CameraInfo] = []
        for index in range(max_index):
            camera = cls(index=index, backend=backend)
            try:
                if not camera.open(width=width, height=height):
                    continue
                frame = camera.read()
                if frame is None:
                    continue
                frame_height, frame_width = frame.shape[:2]
                available.append(
                    CameraInfo(
                        index=index,
                        backend=camera.active_backend,
                        width=frame_width,
                        height=frame_height,
                    )
                )
            finally:
                camera.release()
        return available
