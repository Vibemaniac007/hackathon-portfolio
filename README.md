# Healthcare Hackathon Projects

Two healthcare prototypes from two separate team hackathons I took part in during 2026. Maintained by **Anand Illiveettil Suresh**.

| Project | What it is | Stack |
|---|---|---|
| [PraxisPulse](#praxispulse--crisis-communication-for-medical-practices) 🏆 | Crisis communication between a health authority and medical practices | Java 21, Quarkus, Flutter, vanilla JS, MapLibre |
| [Patient Companion](#patient-companion--robot-escort-for-ct-patients) | Robot escort that recognises and follows CT patients, on-device | Python, OpenCV (YuNet, SFace), Android (Java) |

> 🏆 **Our team won "Best Technical Solution"** with PraxisPulse at the [Healthcare Hackathon Bavaria 2026](https://www.bayern-innovativ.de/en/events-dates/health/detail/healthcare-hackathon-bavaria-hack-until-the-doctor-comes-november/), hosted by **Microsoft** (host and technical partner) at Microsoft Deutschland in Munich, 26–28 November 2026. I worked on the complete backend and frontend development ([details](#my-contribution-to-praxispulse)).

![The team with the Best Technical Solution award](docs/photos/team-award.jpg)

<p align="center"><img src="docs/photos/trophy.jpg" alt="Best Technical Solution trophy, Healthcare Hackathon Bayern München" width="520"></p>

These are hackathon prototypes with fictional demo data. They are not medical devices, not production systems, and not affiliated with or endorsed by any organisation. PraxisPulse is a public renaming of the original challenge entry.

---

## PraxisPulse – crisis communication for medical practices

**Problem.** In a flood, outage or epidemic, a health authority has to reach practices quickly and learn which ones can still work, even when office computers are down.

**Solution.** A phone app for practices and a live dashboard for the authority, sharing one backend and one [API contract](praxispulse/contracts/openapi.yaml).

- Draw an incident area on a live map and ask every practice inside it "Can you work?"
- Answers arrive live and become availability figures per district, region and specialty
- Practices read messages, answer surveys and report disruptions
- German and English UI, light and dark mode

```mermaid
flowchart LR
  A[Practice app<br/>Flutter / web] <-->|REST| B[Quarkus backend]
  C[Authority dashboard<br/>HTML + JS] <-->|REST| B
  B --> D[(H2 in dev<br/>PostgreSQL optional)]
```

### My contribution to PraxisPulse

Complete backend and frontend development within the team:

- **API and backend:** Contract-first REST API (OpenAPI, code generation) in Java 21 and Quarkus, with Hibernate Panache on H2 for development and a PostgreSQL production profile.
- **Messaging and status:** Endpoints for surveys, information messages, answers, disruption reports, notes and a per-practice activity timeline.
- **Sign-in:** PBKDF2-SHA256 password hashing, bearer tokens stored only as hashes, and account blocking that revokes devices.
- **Crisis map:** MapLibre GL map with clustering and heat layers, radius-based incident targeting and a 1 km watch zone.
- **Dashboard and apps:** Vanilla JavaScript dashboard with district and specialty statistics, German/English and dark mode, plus the practice app in Flutter and as a web app.

### Dashboard

![Overview with regional heat map](docs/screenshots/overview.jpg)

| Live crisis map | Reports and statistics |
|---|---|
| ![Live crisis map](docs/screenshots/live-crisis-map.jpg) | ![Reports](docs/screenshots/reports.jpg) |
| **Heat map** | **Status requests** |
| ![Heat map](docs/screenshots/heat-map.jpg) | ![Status requests](docs/screenshots/status-requests.jpg) |

![Practices and doctors](docs/screenshots/practices.jpg)

### Practice app (web version)

<p>
  <img src="docs/screenshots/mobile-login.jpg" alt="Practice app sign-in" width="260">
  <img src="docs/screenshots/mobile-home.jpg" alt="Practice app home with a survey and a warning" width="260">
</p>

### Run it

Needs Java 21 or newer.

```bash
cd praxispulse
./scripts/run-dashboard.sh
```

- Dashboard: <http://localhost:8080/>
- Practice web app: <http://localhost:8080/praxis-v2/> (create an account with `POST /api/authority/accounts` first)
- API docs: <http://localhost:8080/q/swagger-ui>

Backend tests: `cd praxispulse/backend && ./mvnw test`. Flutter app: see [praxispulse/mobile](praxispulse/mobile/README.md).

**Limits.** The dashboard and admin endpoints have **no authentication**: run on trusted networks only. Every backend start **drops and recreates** the tables, so never point it at a real database.

**Data.** Practice locations and specialties come from © OpenStreetMap contributors ([ODbL](https://opendatacommons.org/licenses/odbl/)); district boundaries from deutschlandGeoJSON. Names, doctors and availability are fictional. The map needs an internet connection.

---

## Patient Companion – robot escort for CT patients

**Event.** Built by Team 404 Patient Not Found at the [Siemens Healthineers Robotics and AI Hackathon 2026](https://innovation.siemens-healthineers.com/shift/robotics-and-ai-hackathon-2026/overview) (Erlangen, 22–24 October 2026), for the challenge "Smart robotic patient companion".

### My contribution to Patient Companion

Backend and frontend development within the team:

- **Console server:** Dependency-light Python HTTP server with threaded camera workers, MJPEG video streams, a JSON state API and key-protected HTTPS access on the local network.
- **Escort logic:** State machine covering consent, identification, staff confirm or reject (three attempts), guiding, patient-lost alarm and help requests.
- **Perception:** On-device face detection (YuNet) and recognition (SFace) with OpenCV, using a cosine threshold plus a top-two margin, and frame-by-frame target following.
- **Screens:** Staff console and patient screen in plain JavaScript, with browser camera capture and spoken prompts.
- **Privacy and limits:** Face templates stay in memory and are deleted at trip end. Robot motion and the gateway are simulated.

**Problem.** Patients need guiding from reception to the changing room and the CT room, and staff need to know if one goes missing.

**Solution.** A staff console and a patient screen for a service robot. With consent, the camera recognises the patient, follows them, and raises **Patient lost** when they drop out of view.

- Face detection (YuNet) and recognition (SFace) run locally; no cloud calls
- Consent before capture; staff can confirm or reject an identity
- Face templates kept in memory only and deleted at trip end
- Android companion app for the robot tablet

![Staff console](docs/screenshots/companion-guiding.jpg)

<img src="docs/screenshots/companion-patient.jpg" alt="Patient screen" width="420">

How to run, and what is simulated: [patient-companion/README.md](patient-companion/README.md).

---

## What is deliberately not in this repository

Collected face images and other data, keys, tokens, keystores, built APKs, model weights, slide decks, third-party documents and the robot vendor's interface files.

## Licence

[MIT](LICENSE). Third-party data and models keep their own licences. The photos in `docs/photos` show real people and are **not** covered by the MIT licence.
