"""Escort workflow for the Companion Console: pure state, no camera, HTTP or robot I/O.

Route: Reception (pick-up) -> Changing Room (prepare) -> assigned CT room.
Registered patients (with biometric consent) are identified against the gallery; a match on the
selected patient starts guiding automatically when auto_confirm is on, otherwise staff confirm.
Unregistered patients are asked for photo consent and registered live. At most three attempts.
Robot motion and ACU messages are simulated and logged as such; nothing is commanded.
"""
from collections import deque
import time

ATTEMPTS = 3
SPEECH = {
    'IDENTIFYING': 'Hello {name}. Please look at my camera so I can check it is you.',
    'CONSENT': 'Hello {name}. May I take your photo so I can recognise you on the way?',
    'REGISTERING': 'Please look at my camera and hold still for a moment.',
    'CONFIRM_IDENTITY': 'Thank you. A staff member will confirm your identity.',
    'IDENTITY_BLOCKED': 'Please wait here, a staff member is coming to help you.',
    'GUIDING_ACTIVE': 'Please follow me to the {next}.',
    'PATIENT_LOST_ALERT': 'Please follow me, I am waiting for you.',
    'AT_CHANGING_ROOM': 'This is the changing room. Tap "I am ready" when you are done.',
    'AT_CT_ROOM': 'We have arrived at {room}. The CT team will take care of you now.',
    'TRIP_COMPLETE': 'Thank you, {name}. Your photo has been deleted. Take care!',
}


class Escort:
    def __init__(self, patients, appointments, rooms, clock=time.monotonic, alert_after=10.0):
        self.patients = {p['patient_id']: p for p in patients}
        self.appointments = sorted(appointments, key=lambda a: a['appointment_time'])
        self.rooms = {r['room_id']: r['room_name'] for r in rooms}
        self.clock, self.t0 = clock, clock()
        self.log = deque(maxlen=200)
        self.version = 0
        self.completed = set()
        self.auto_confirm = True
        self.alert_after = alert_after  # seconds lost before the staff "patient missing" alarm
        self.reset()

    # ---- helpers -------------------------------------------------------------------------
    def reset(self):
        self.state = 'IDLE'
        self.patient = None          # dict(patient_id, name, registered, room, appointment_id)
        self.route, self.stop = ['Reception', 'Changing Room', 'CT Room'], 0
        self.attempts, self.lost_count = ATTEMPTS, 0
        self.face_stored, self.tracking = False, False
        self.identity = None         # dict(score, matched) from registration / identification
        self.detected = None         # latest face seen while identifying: dict(patient_id, name, score)
        self.help = None
        self.banner = None
        self.lost_since = None       # clock time the patient was lost
        self.alarm = None            # escalated "patient missing" alert for staff
        self.speech = ''
        self.version += 1

    def _event(self, kind, text):
        self.log.appendleft(dict(t=round(self.clock() - self.t0, 1), kind=kind, text=text))
        self.version += 1

    def _set(self, state, reason=''):
        if state != self.state:
            self._event('STATE', f'{self.state} -> {state}' + (f' ({reason})' if reason else ''))
            self.state = state
        template = SPEECH.get(state)
        if template:
            self.say(template.format(name=self.patient['name'] if self.patient else '',
                                     next=self.next_stop or '', room=self.route[-1]))

    def say(self, text):
        self.speech = text
        self._event('SPEECH', text)

    @property
    def next_stop(self):
        return self.route[self.stop + 1] if self.patient and self.stop + 1 < len(self.route) else None

    def _require(self, *states):
        if self.state not in states:
            raise ValueError(f'Not allowed while {self.state}')

    # ---- staff / patient actions -----------------------------------------------------------
    def start(self, appointment_id=None, patient_id=None, name=None):
        self._require('IDLE', 'TRIP_COMPLETE')
        if appointment_id:
            appt = next((a for a in self.appointments if a['appointment_id'] == appointment_id), None)
            if appt is None:
                raise ValueError('Unknown appointment')
            p = self.patients.get(appt['patient_id'], {})
            patient = dict(patient_id=appt['patient_id'], name=p.get('patient_alias', appt['patient_id']),
                           registered=p.get('registration_status') == 'Registered',
                           room=self.rooms.get(appt['ct_room_id'], appt['ct_room_id']), appointment_id=appointment_id,
                           language=p.get('preferred_language', ''), time=appt['appointment_time'],
                           consented=p.get('biometric_consent') == 'True')
        else:
            patient_id, name = (patient_id or '').strip(), (name or '').strip()
            if not patient_id or not name or len(patient_id) > 32 or len(name) > 64:
                raise ValueError('Enter a patient ID and name')
            patient = dict(patient_id=patient_id, name=name, registered=False, room='CT Exam Room 1',
                           appointment_id=None, language='', time='', consented=False)
        self.reset()
        self.patient = patient
        self.route = ['Reception', 'Changing Room', patient['room']]
        self._event('EVENT', f'escort_started {patient["patient_id"]}')
        if patient['registered'] and patient['consented']:
            self._set('IDENTIFYING', 'registered patient: scanning gallery')
        else:
            self._set('CONSENT', 'staff started escort')

    def detect(self, patient_id, score):
        """Vision saw a face while identifying that is not (yet) the selected patient."""
        if self.state != 'IDENTIFYING':
            return
        name = self.patients.get(patient_id, {}).get('patient_alias', patient_id) if patient_id else 'Unknown'
        changed = (self.detected or {}).get('patient_id') != patient_id
        self.detected = dict(patient_id=patient_id, name=name, score=round(float(score), 3))
        self.version += 1
        if changed and patient_id and patient_id != self.patient['patient_id']:
            self._event('EVENT', f'wrong_patient_detected {patient_id} ({name}) score={score:.2f}')

    def identified(self, score):
        """Vision matched the selected patient against the gallery on consecutive frames."""
        self._require('IDENTIFYING')
        self.face_stored, self.detected = True, None
        self.identity = dict(score=round(float(score), 3), matched=True)
        self._event('EVENT', f'gallery_match {self.patient["patient_id"]} score={score:.2f}')
        if not self.auto_confirm:
            self._set('CONFIRM_IDENTITY', 'awaiting staff')
            return
        self.tracking = True
        self._event('EVENT', f'identity_auto_confirmed {self.patient["patient_id"]} (auto-confirm on)')
        self._set('GUIDING_ACTIVE', f'identified->{self.next_stop}')
        self._event('ACU', f'instruction START_GUIDANCE {self.next_stop} (simulated)')

    def consent(self, accepted):
        self._require('CONSENT')
        if accepted:
            self._set('REGISTERING', 'patient consented to photo')
        else:
            self.tracking = False
            self._event('EVENT', 'photo_declined: guiding without face tracking')
            self._set('GUIDING_ACTIVE', 'no photo, staff accompany')

    def enrolled(self, score, matched):
        """Vision finished capturing the face. score: similarity to the stored gallery template, if any."""
        self._require('REGISTERING')
        self.face_stored = True
        self.identity = dict(score=None if score is None else round(float(score), 3), matched=bool(matched))
        self._event('EVENT', 'face_registered' + ('' if score is None else f' gallery_score={score:.2f}'))
        self._set('CONFIRM_IDENTITY', 'awaiting staff')

    def decide(self, accepted):
        self._require('CONFIRM_IDENTITY')
        if accepted:
            self.tracking = True
            self._event('EVENT', f'identity_confirmed_by_staff {self.patient["patient_id"]}')
            self._set('GUIDING_ACTIVE', f'registered->{self.next_stop}')
            self._event('ACU', f'instruction START_GUIDANCE {self.next_stop} (simulated)')
            return
        self.attempts -= 1
        self.face_stored, self.identity = False, None
        self._event('EVENT', f'identity_rejected_by_staff ({self.attempts} attempts left)')
        if self.attempts > 0:
            self._set('IDENTIFYING' if self.patient['registered'] and self.patient['consented'] else 'REGISTERING', 'retry')
        else:
            self._set('IDENTITY_BLOCKED', 'three attempts used')
            self.raise_help('system', 'Identity could not be confirmed after three attempts')

    def lost(self, reason='similarity_low'):
        if self.state != 'GUIDING_ACTIVE' or not self.tracking:
            return
        self.lost_count += 1
        self.lost_since = self.clock()
        self.banner = f'Patient not with the robot ({reason.replace("_", " ")}) - robot paused and calling the patient.'
        self._event('EVENT', f'patient_lost_{reason}')
        self._set('PATIENT_LOST_ALERT', reason)
        self._event('ACU', 'instruction PAUSE_GUIDANCE_LOST_PATIENT (simulated)')
        self._event('MOTOR', 'base velocity halted (simulated)')

    def reacquired(self):
        if self.state != 'PATIENT_LOST_ALERT':
            return
        missing = self.clock() - self.lost_since if self.lost_since is not None else 0
        self.banner, self.lost_since = None, None
        if self.alarm:
            self._event('EVENT', f'patient_found after {missing:.0f}s missing')
            self.alarm = None
        self._event('EVENT', 'patient_reacquired')
        self._set('GUIDING_ACTIVE', 'patient back in view')
        self._event('ACU', 'instruction RESUME_GUIDANCE (simulated)')
        self._event('MOTOR', 'base velocity resumed (simulated)')

    def tick(self):
        """Escalate a lost patient to a staff alarm after alert_after seconds. True when it fires."""
        if self.state != 'PATIENT_LOST_ALERT' or self.lost_since is None or self.alarm:
            return False
        missing = self.clock() - self.lost_since
        if missing < self.alert_after:
            return False
        p = self.patient
        self.alarm = dict(patient_id=p['patient_id'], name=p['name'], heading=self.next_stop,
                          since=round(self.lost_since - self.t0, 1), acknowledged=False)
        self.banner = f'{p["name"]} has been missing for over {self.alert_after:.0f} s - staff alerted.'
        self._event('EVENT', f'patient_missing_alert {p["patient_id"]} ({missing:.0f}s not seen)')
        self._event('ACU', 'instruction ALERT_STAFF_PATIENT_MISSING (simulated)')
        return True

    def acknowledge(self):
        if self.alarm and not self.alarm['acknowledged']:
            self.alarm['acknowledged'] = True
            self._event('EVENT', 'missing_alert_acknowledged by staff')

    def arrived(self, location):
        if not self.patient:
            raise ValueError('Start an escort first')
        if location == 'Reception':
            self._event('EVENT', 'robot_at_reception (simulated)')
            return
        if location != self.next_stop:
            raise ValueError(f'Next stop is {self.next_stop or "none"}')
        self._require('GUIDING_ACTIVE', 'PATIENT_LOST_ALERT')
        self.stop += 1
        self.banner, self.lost_since, self.alarm = None, None, None
        self._event('MOTOR', f'arrived at {location} (simulated)')
        self._set('AT_CHANGING_ROOM' if location == 'Changing Room' else 'AT_CT_ROOM', f'arrived {location}')

    def ready(self):
        """Patient finished changing, or staff mark the scan done."""
        self._require('AT_CHANGING_ROOM', 'AT_CT_ROOM')
        if self.state == 'AT_CHANGING_ROOM':
            self._set('GUIDING_ACTIVE', f'patient ready -> {self.next_stop}')
            self._event('ACU', f'instruction START_GUIDANCE {self.next_stop} (simulated)')
            return
        self.completed.add(self.patient['appointment_id'] or self.patient['patient_id'])
        self.face_stored, self.tracking = False, False
        self._set('TRIP_COMPLETE', 'scan done')
        self._event('EVENT', 'faces_deleted_after_trip')

    def raise_help(self, source, reason='Help requested'):
        self.help = dict(source=source, reason=reason, t=round(self.clock() - self.t0, 1))
        self._event('EVENT', f'help_requested by {source}: {reason}')
        self._event('ACU', 'instruction CALL_STAFF (simulated)')

    def clear_help(self):
        if self.help:
            self.help = None
            self._event('EVENT', 'help_resolved by staff')

    def faces_deleted(self):
        was_tracking = self.state in ('GUIDING_ACTIVE', 'PATIENT_LOST_ALERT') and self.tracking
        self.face_stored, self.tracking, self.identity = False, False, None
        self._event('EVENT', 'all_faces_deleted by staff' + (' - tracking stopped' if was_tracking else ''))
        if self.state == 'PATIENT_LOST_ALERT':
            self.banner, self.lost_since, self.alarm = None, None, None
            self._set('GUIDING_ACTIVE', 'tracking stopped')
        elif self.state in ('REGISTERING', 'CONFIRM_IDENTITY', 'IDENTIFYING'):
            self._set('IDENTIFYING' if self.patient['registered'] and self.patient['consented'] else 'REGISTERING',
                      'faces deleted, scan again')

    def end(self):
        if self.patient:
            self._event('EVENT', f'trip_ended {self.patient["patient_id"]}')
        self.reset()
        self._event('STATE', '-> IDLE (end trip & reset)')

    # ---- read model ------------------------------------------------------------------------
    def snapshot(self):
        appointments = []
        for a in self.appointments:
            p = self.patients.get(a['patient_id'], {})
            active = bool(self.patient and self.patient.get('appointment_id') == a['appointment_id'])
            appointments.append(dict(id=a['appointment_id'], time=a['appointment_time'], date=a['appointment_date'],
                                     patient_id=a['patient_id'], name=p.get('patient_alias', a['patient_id']),
                                     room=self.rooms.get(a['ct_room_id'], a['ct_room_id']),
                                     language=p.get('preferred_language', ''),
                                     status='done' if a['appointment_id'] in self.completed else 'active' if active else 'scheduled'))
        return dict(state=self.state, patient=self.patient, route=self.route, stop=self.stop, next_stop=self.next_stop,
                    attempts=self.attempts, lost_count=self.lost_count, face_stored=self.face_stored,
                    tracking=self.tracking, identity=self.identity, help=self.help, banner=self.banner,
                    speech=self.speech, log=list(self.log)[:60], appointments=appointments, version=self.version,
                    detected=self.detected, auto_confirm=self.auto_confirm, alarm=self.alarm,
                    alert_after=self.alert_after,
                    lost_for=None if self.lost_since is None else round(self.clock() - self.lost_since, 1))
