import json
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import sent_copy
from mail_template import MailError

A, T = 'a@one.test', 'boss@two.test'


class Box:
    """A mailbox with one Sent folder."""
    def __init__(self):
        self.mails, self.valid = {}, 7

    def add(self, uid, raw, when=None):
        self.mails[uid] = (raw, when or time.time() + 5)

    def list(self):
        return 'OK', [b'(\\HasNoChildren) "/" INBOX', b'(\\HasNoChildren \\Sent) "/" "Sent"', b'(\\Trash) "/" "Trash"']

    def status(self, folder, what):
        assert folder == '"Sent"'
        return 'OK', [b'"Sent" (UIDVALIDITY %d UIDNEXT %d)' % (self.valid, max(self.mails, default=0) + 1)]

    def select(self, folder, readonly):
        assert readonly
        return 'OK', [b'1']

    def uid(self, op, *rest):
        if op == 'SEARCH':
            low = int(rest[1].split()[1].split(':')[0])
            hit = [u for u in self.mails if u >= low] or sorted(self.mails)[-1:]
            return 'OK', [b' '.join(b'%d' % u for u in hit)]
        raw, when = self.mails[int(rest[0])]
        date = time.strftime('"%d-%b-%Y %H:%M:%S +0000"', time.gmtime(when)).encode()
        return 'OK', [(b'1 (UID %s INTERNALDATE %s BODY[] {1}' % (rest[0].encode(), date), raw), b')']

    def logout(self):
        pass


class Smtp:
    def __init__(self):
        self.out, self.fail = [], None

    def sendmail(self, sender, to, raw):
        if self.fail:
            raise self.fail
        self.out.append((sender, to, raw))

    def quit(self):
        pass


def mail(n, extra=b''):
    return b'From: a@one.test\r\nTo: x@three.test\r\nBcc: gizli@three.test,\r\n y@three.test\r\n' + extra + b'Message-ID: <%d@one.test>\r\nSubject: s\r\n\r\nBcc: metin\r\n' % n


class SentCopyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.box, self.smtp = Box(), Smtp()
        for name, value in (('STATE', Path(folder.name) / 's'), ('_imap', lambda e, p: self.box), ('_smtp', lambda e, p: self.smtp)):
            p = patch.object(sent_copy, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.box.add(1, mail(1))

    def start(self, **more):
        return sent_copy.run(dict({'op': 'sent-copy', 'email': A, 'target': T, 'password': 'p', 'confirm': sent_copy.CONFIRM}, **more))

    def test_only_new_mail_goes_once(self):
        self.assertNotIn('password', self.start())
        self.assertEqual(stat.S_IMODE((sent_copy.STATE / 'accounts.json').stat().st_mode), 0o600)
        sent_copy.tick()
        self.assertEqual(self.smtp.out, [])
        self.box.add(2, mail(2))
        sent_copy.tick()
        sent_copy.tick()
        self.assertEqual(len(self.smtp.out), 1)
        sender, to, raw = self.smtp.out[0]
        self.assertEqual((sender, to), (A, [T]))
        self.assertNotIn(b'gizli@three.test', raw)
        self.assertNotIn(b'y@three.test', raw)
        self.assertTrue(raw.endswith(b'\r\n\r\nBcc: metin\r\n'))
        self.assertTrue(raw.startswith(b'X-AGFO-Kopya: 1\r\nFrom:'))
        self.box.add(3, raw)
        sent_copy.tick()
        self.assertEqual(len(self.smtp.out), 1)

    def test_rebuilt_folder_does_not_repeat(self):
        self.start()
        self.box.add(2, mail(2))
        sent_copy.tick()
        self.box.valid = 8
        self.box.mails[1] = (mail(1), time.time() - 9999)
        sent_copy.tick()
        self.assertEqual(len(self.smtp.out), 1)

    def test_target_already_a_recipient(self):
        self.start()
        self.box.add(2, mail(2, b'Cc: Boss <Boss@Two.test>\r\n'))
        sent_copy.tick()
        self.assertEqual(self.smtp.out, [])

    def test_temporary_refusal_is_retried_and_permanent_is_skipped(self):
        self.start()
        self.box.add(2, mail(2))
        self.smtp.fail = sent_copy.smtplib.SMTPDataError(451, b'later')
        sent_copy.tick()
        self.assertTrue(sent_copy.items()['items'][0]['error'])
        self.smtp.fail = None
        sent_copy.tick()
        self.assertEqual(len(self.smtp.out), 1)
        self.assertEqual(sent_copy.items()['items'][0]['error'], '')
        self.box.add(3, mail(3))
        self.smtp.fail = sent_copy.smtplib.SMTPRecipientsRefused({T: (550, b'no')})
        sent_copy.tick()
        self.smtp.fail = None
        sent_copy.tick()
        self.assertEqual(len(self.smtp.out), 1)

    def test_change_and_remove(self):
        with self.assertRaises(MailError):
            self.start(password='')
        with self.assertRaises(MailError):
            self.start(confirm='')
        with self.assertRaises(MailError):
            self.start(target=A)
        self.start()
        self.start(password='', target='c@two.test')
        listed = sent_copy.run({'op': 'sent-copies'})
        self.assertEqual(listed['items'][0]['targets'], ['c@two.test'])
        self.assertNotIn('"p"', json.dumps(listed))
        self.assertEqual(self.start(target='')['password'], 'p')
        self.assertEqual(sent_copy.items(), {'items': []})
        with self.assertRaises(MailError):
            self.start(target='')


if __name__ == '__main__':
    unittest.main()
