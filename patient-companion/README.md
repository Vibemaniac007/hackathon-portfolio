# Patient Companion

Team 404 Patient Not Found, [Siemens Healthineers Robotics and AI Hackathon 2026](https://innovation.siemens-healthineers.com/shift/robotics-and-ai-hackathon-2026/overview) (Erlangen, 22–24 October 2026). I worked on the backend and frontend development.

Robot escort prototype for CT patients: recognise (with consent), guide, follow, and alert staff when the patient is lost.

## Setup

Python 3.9+. Run from this folder.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m src.recognition.download_models   # fetches YuNet and SFace, checksum-verified
python -m unittest discover -s tests
```

## Staff console and patient screen

```bash
python -m src.console.server --front-camera 0
```

- Staff console: <http://127.0.0.1:8780/>
- Patient screen: <http://127.0.0.1:8780/patient>

The appointment list reads `data/patients.csv`, `data/appointments.csv` and `data/ct_rooms.csv`, which are not published. Generate your own with consenting volunteers:

```bash
python -m src.data_collection.collect_faces --camera-index 0 --patient-id P001 --split enrollment --pose frontal
python -m src.data_collection.generate_patients --appointment-date 2026-10-24
```

## Layout

| Folder | Contents |
|---|---|
| `src/console` | Web console, patient screen, trip state |
| `src/recognition`, `src/tracking` | Face recognition and target following |
| `src/data_collection` | Consent-gated capture tools |
| `src/integration`, `src/demo` | Local recognition service and demo scripts |
| `tracker` | Face tracker prototype |
| `android-companion` | Android app for the robot |

## Limits

- Robot base and gateway are **simulated** in the console; nothing commands the robot.
- No liveness or anti-spoofing check: a photograph could match. Not for clinical use.
- The recognition threshold is the OpenCV default, not calibrated.
- The Android app needs the robot vendor's AIDL camera interfaces, which are not redistributed here. Add them under `android-companion/aidl/` before building.
