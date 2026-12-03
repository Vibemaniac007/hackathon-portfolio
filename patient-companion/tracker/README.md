# Single-person face tracking prototype (laptop camera)

This local prototype enrolls one consenting test volunteer from the laptop-connected camera, then detects faces in the camera feed and highlights the best face match as `TARGET`. Other detected faces are shown as `OTHER`. It keeps the enrolled face template in memory only and does not save camera images or face templates to disk.

## Requirements

- Windows 10/11, Python 3.10 or newer recommended
- A connected USB camera (for example, your SVPRO camera)
- Internet access on first run to download the two model files

## Run on Windows

1. Extract this ZIP to a normal folder, e.g. `D:\course\Hackathon\Robotic_siemes\face-tracker`.
2. Open PowerShell in that folder.
3. Run:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python track_target_face.py --camera-index 0 --width 1280 --height 720
```

If camera index 0 is not the SVPRO camera, close the program and try `--camera-index 1` (or the index reported by your existing `camera_test.py --list`). You can request 1920x1200, but 1280x720 is a better starting point for a live prototype.

The first run downloads these ONNX models into the local `models` folder:
- YuNet face detector: https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet
- SFace face recognizer: https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface

## Use it

1. Stand alone in front of the camera with a clear, well-lit face.
2. Press `E` to enroll. Keep only your face in view until the five-frame enrollment completes.
3. Ask consenting test volunteers to enter the frame. The best matching face is outlined in green and marked `TARGET`; other detected faces are marked `OTHER`.
4. Press `R` to forget the person and enroll another. Press `Q` or `Esc` to quit.

## Notes and limitations

- The cosine-similarity threshold defaults to `0.363` as a starting value; it is not a guaranteed clinical identity threshold. Test false matches and missed matches with your actual camera, distance, lighting, and angles. You can tune it with `--threshold`.
- This is face re-identification on each frame with a short displayed trajectory, not a persistent person tracker when a face is turned away, occluded, or out of view.
- A face match is not proof of a patient's identity and is not anti-spoofing/liveness detection. Keep human/registered-ID confirmation in the loop; never use this prototype alone to authorize a medical scan.
- Use only consenting volunteers. The script does not deliberately save images or face templates, but camera frames exist transiently in RAM while processing.
- This is a laptop prototype. It is not deployed to the KettyBot or connected to ACU yet. Robot integration is a later step, after validating camera input and matching.
