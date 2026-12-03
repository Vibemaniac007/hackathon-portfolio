import unittest
from src.console.state import Escort

PATIENTS = [dict(patient_id='P001', patient_alias='Patient A', registration_status='Registered', preferred_language='English')]
APPOINTMENTS = [dict(appointment_id='DEMO-P001', patient_id='P001', appointment_date='2026-10-24',
                     appointment_time='10:00', ct_room_id='CT_01', changing_required='False')]
ROOMS = [dict(room_id='CT_01', room_name='Demo CT Room 1')]


class EscortTests(unittest.TestCase):
    def setUp(self):
        self.e = Escort(PATIENTS, APPOINTMENTS, ROOMS, clock=lambda: 0.0)

    def registered(self):
        self.e.start('DEMO-P001')
        self.e.consent(True)
        self.e.enrolled(.71, True)

    def test_full_trip(self):
        self.registered()
        self.assertEqual(self.e.state, 'CONFIRM_IDENTITY')
        self.e.decide(True)
        self.assertEqual((self.e.state, self.e.next_stop), ('GUIDING_ACTIVE', 'Changing Room'))
        self.e.arrived('Changing Room')
        self.e.ready()
        self.assertEqual(self.e.next_stop, 'Demo CT Room 1')
        self.e.arrived('Demo CT Room 1')
        self.e.ready()
        self.assertEqual(self.e.state, 'TRIP_COMPLETE')
        self.assertFalse(self.e.face_stored)
        self.assertEqual(self.e.snapshot()['appointments'][0]['status'], 'done')

    def test_identity_needs_staff_and_blocks_after_three_rejections(self):
        self.e.start('DEMO-P001')
        self.e.consent(True)
        for _ in range(3):
            self.e.enrolled(.2, False)
            self.e.decide(False)
        self.assertEqual(self.e.state, 'IDENTITY_BLOCKED')
        self.assertIsNotNone(self.e.help)
        with self.assertRaises(ValueError):
            self.e.decide(True)

    def test_lost_and_reacquired_only_while_tracking(self):
        self.e.start('DEMO-P001')
        self.e.consent(False)  # no photo: guiding without tracking, never "lost"
        self.e.lost()
        self.assertEqual(self.e.state, 'GUIDING_ACTIVE')
        self.e.end()
        self.registered()
        self.e.decide(True)
        self.e.lost()
        self.assertEqual(self.e.state, 'PATIENT_LOST_ALERT')
        self.assertEqual(self.e.speech, 'Please follow me, I am waiting for you.')
        self.assertTrue(any(x['kind'] == 'MOTOR' and 'simulated' in x['text'] for x in self.e.log))
        self.e.reacquired()
        self.assertEqual((self.e.state, self.e.lost_count, self.e.banner), ('GUIDING_ACTIVE', 1, None))

    def test_out_of_order_arrival_and_start_are_rejected(self):
        self.registered()
        self.e.decide(True)
        with self.assertRaises(ValueError):
            self.e.arrived('Demo CT Room 1')
        with self.assertRaises(ValueError):
            self.e.start('DEMO-P001')

    def test_manual_patient_and_validation(self):
        with self.assertRaises(ValueError):
            self.e.start(patient_id='', name='')
        self.e.start(patient_id='P-4471', name='Mr. Yilmaz')
        self.assertFalse(self.e.patient['registered'])
        self.assertEqual(self.e.state, 'CONSENT')

    def test_registered_patient_is_identified_and_auto_started(self):
        e = Escort([dict(PATIENTS[0], biometric_consent='True')], APPOINTMENTS, ROOMS, clock=lambda: 0.0)
        e.start('DEMO-P001')
        self.assertEqual(e.state, 'IDENTIFYING')
        e.detect('P003', .8)  # someone else: keep scanning
        self.assertEqual((e.state, e.detected['patient_id']), ('IDENTIFYING', 'P003'))
        e.identified(.82)
        self.assertEqual((e.state, e.tracking, e.face_stored), ('GUIDING_ACTIVE', True, True))
        self.assertTrue(any('auto_confirmed' in x['text'] for x in e.log))

    def test_auto_confirm_off_requires_staff(self):
        e = Escort([dict(PATIENTS[0], biometric_consent='True')], APPOINTMENTS, ROOMS, clock=lambda: 0.0)
        e.auto_confirm = False
        e.start('DEMO-P001')
        e.identified(.82)
        self.assertEqual(e.state, 'CONFIRM_IDENTITY')
        e.decide(False)
        self.assertEqual(e.state, 'IDENTIFYING')

    def test_missing_alarm_after_window_then_found(self):
        now = [0.0]
        e = Escort(PATIENTS, APPOINTMENTS, ROOMS, clock=lambda: now[0], alert_after=10)
        e.start('DEMO-P001'); e.consent(True); e.enrolled(.7, True); e.decide(True)
        e.lost()
        now[0] = 9.0
        self.assertFalse(e.tick())          # still inside the 10 s window
        now[0] = 10.5
        self.assertTrue(e.tick())           # fires once
        self.assertFalse(e.tick())
        self.assertEqual((e.alarm['patient_id'], e.alarm['heading'], e.snapshot()['lost_for']), ('P001', 'Changing Room', 10.5))
        e.acknowledge()
        self.assertTrue(e.alarm['acknowledged'])
        now[0] = 14.0
        e.reacquired()
        self.assertIsNone(e.alarm)
        self.assertTrue(any('patient_found after 14s' in x['text'] for x in e.log))

    def test_no_alarm_when_reacquired_in_time(self):
        now = [0.0]
        e = Escort(PATIENTS, APPOINTMENTS, ROOMS, clock=lambda: now[0], alert_after=10)
        e.start('DEMO-P001'); e.consent(True); e.enrolled(.7, True); e.decide(True)
        e.lost(); now[0] = 4.0; e.reacquired(); now[0] = 30.0
        self.assertFalse(e.tick())
        self.assertIsNone(e.snapshot()['lost_for'])

    def test_delete_faces_stops_tracking(self):
        self.registered()
        self.e.decide(True)
        self.e.lost()
        self.e.faces_deleted()
        self.assertEqual(self.e.state, 'GUIDING_ACTIVE')
        self.assertFalse(self.e.tracking)


if __name__ == '__main__':
    unittest.main()
