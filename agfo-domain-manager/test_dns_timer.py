import unittest
from unittest.mock import Mock

import dns_timer as timer


class DNSTimer(unittest.TestCase):
    def effective(self,monotonic=None):
        if monotonic is None:
            monotonic='TimersMonotonic={ OnBootUSec=15min ; next_elapse=0 }\nTimersMonotonic={ OnUnitInactiveUSec=15min ; next_elapse=3h 22min }'
        return '\n'.join([
            'LoadState=loaded','FragmentPath='+timer.FRAGMENT,'Unit='+timer.SERVICE,
            monotonic,'OnClockChange=no','OnTimezoneChange=no',
            'AccuracyUSec=10s','RandomizedDelayUSec=0'])

    def verify(self,text):
        run=Mock(return_value=text)
        result=timer.verify_schedule(run=run)
        self.assertIn('TimersMonotonic',run.call_args.args[-1])
        return result

    def test_effective_15_minute_schedule_in_either_array_format(self):
        self.assertEqual(self.verify(self.effective())['interval_seconds'],900)
        single='TimersMonotonic={ OnUnitInactiveUSec=15min ; next_elapse=20h } { OnBootUSec=15min ; next_elapse=0 }'
        self.assertEqual(self.verify(self.effective(single))['on_boot_seconds'],900)

    def test_empty_calendar_array_can_be_omitted_or_explicitly_blank(self):
        # systemd v255's array printer omits this property even with --all.
        for suffix in ('','\nTimersCalendar=','\nTimersCalendar=\nTimersCalendar='):
            with self.subTest(suffix=suffix):
                self.assertEqual(self.verify(self.effective()+suffix)['interval_seconds'],900)

    def test_render_is_one_boot_and_one_repeating_15_minute_timer(self):
        fields=[line for line in timer.render_timer().splitlines() if line.startswith('On')]
        self.assertEqual(fields,['OnBootSec=15min','OnUnitInactiveSec=15min'])
        self.assertNotIn('60s',timer.render_timer())

    def test_loaded_sixty_second_override_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError,'15 minutes'):
            self.verify(self.effective().replace('OnUnitInactiveUSec=15min','OnUnitInactiveUSec=1min'))

    def test_dropin_additional_monotonic_trigger_is_rejected(self):
        original=self.effective()
        extra='\nTimersMonotonic={ OnUnitActiveUSec=1min ; next_elapse=1h }'
        with self.assertRaisesRegex(RuntimeError,'monotonic'):
            self.verify(original+extra)

    def test_dropin_calendar_or_clock_triggers_are_rejected(self):
        for bad in (self.effective()+'\nTimersCalendar={ OnCalendar=*-*-* *:*:00 ; next_elapse=0 }',
                    self.effective().replace('OnClockChange=no','OnClockChange=yes')):
            with self.subTest(output=bad),self.assertRaises(RuntimeError):self.verify(bad)

    def test_missing_or_duplicate_properties_do_not_pass(self):
        for bad in (self.effective().replace('LoadState=loaded\n',''),
                    self.effective()+'\nUnit='+timer.SERVICE,
                    self.effective().replace('OnBootUSec','OnUnitInactiveUSec'),
                    self.effective().replace('TimersMonotonic={','TimersMonotonic=ignored {',1)):
            with self.subTest(output=bad),self.assertRaises(RuntimeError):self.verify(bad)

    def test_empty_calendar_line_cannot_hide_real_or_invalid_entry(self):
        for entry in ('{ OnCalendar=*-*-* *:*:00 ; next_elapse=0 }','[unprintable]','null','{}','0'):
            with self.subTest(entry=entry),self.assertRaisesRegex(RuntimeError,'calendar schedule'):
                self.verify(self.effective()+'\nTimersCalendar=\nTimersCalendar='+entry)

    def test_wrong_unit_fragment_or_timing_policy_rejected(self):
        for old,new in ((timer.SERVICE,'other.service'),(timer.FRAGMENT,'/run/systemd/system/'+timer.UNIT),
                        ('AccuracyUSec=10s','AccuracyUSec=1h'),('RandomizedDelayUSec=0','RandomizedDelayUSec=5min')):
            with self.subTest(old=old),self.assertRaises(RuntimeError):
                self.verify(self.effective().replace(old,new))


if __name__=='__main__':
    unittest.main()
