import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from Schedule.schedule import Store
from people import ADMIN
from time_off import Overlap, conflicts, overlaps, interval


class TimeOffTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name)/'Schedule'/'data')
        self.actor = ADMIN
        self.store.current_actor = lambda: self.actor
        self.people = self.store.people
        self.boss = 'Yaru Xu'
        self.assign(True)
        self.day = '2026-12-31'
        self.request = dict(first=self.day, last=self.day, period='am')
        self.shift = dict(id='x', staff=ADMIN, pi='Shenglei Yuan', date=self.day,
                          start='09:00', end='11:00', task='Test')

    def assign(self, value):
        p = next(p for p in self.people.active() if p['name']==self.boss)
        self.people.action(dict(p, kind='save', supervisor=value), ADMIN)

    def act(self, action, row=None, **kwargs):
        data = dict(action=action, actor=self.actor, **kwargs)
        if row:
            data.update(id=row['id'], revision=row['revision'])
        return self.store.leave.change(data)['items']

    def test_permissions(self):
        row, = self.act('create', **self.request)
        self.assertEqual(row['state'], 'pending')
        with self.assertRaises(ValueError):
            self.act('approve', row)
        self.actor = 'Chenyu Wei'
        for op in ('approve','reject','edit','cancel'):
            with self.assertRaises(ValueError):
                self.act(op, row)
        self.actor = self.boss
        with self.assertRaises(PermissionError):
            self.people.action(dict(kind='remove'), self.actor)
        approved, = self.act('approve', row)
        self.assertEqual(approved['state'], 'approved')
        with self.assertRaises(ValueError):
            self.act('reject', row)
        self.actor = ADMIN
        edited, = self.act('edit', approved, **self.request)
        self.assertEqual(edited['state'], 'pending')
        self.actor = self.boss
        self.assign(False)
        with self.assertRaises(ValueError):
            self.act('approve', edited)
        self.assign(True)
        self.act('reject', edited)
        self.actor = ADMIN
        rejected, = self.store.leave.read()['items']
        self.assertEqual(rejected['state'],'rejected')
        self.assertFalse(self.act('cancel',rejected))

    def test_roles(self):
        for name in ['Chenyu Wei','Shenglei Yuan',ADMIN,self.boss]:
            self.actor = name
            row = self.act('create',**self.request)[-1]
            self.assertEqual(row['state'],'approved' if name==self.boss else 'pending')
            self.assertEqual(row['name'],name)
        self.actor = ADMIN
        with self.assertRaises(ValueError):
            self.act('approve',self.store.leave.read()['items'][0])
        self.assertFalse(self.store.leave.read()['supervisor'])

    def test_ranges(self):
        span = interval(dict(self.request,last='2027-01-03',period='custom',start='15:00',end='10:00'))
        self.assertFalse(overlaps(span,interval(self.request)))
        self.assertTrue(overlaps(span,interval(dict(self.request,last='2027-01-03'))))
        morning = interval(dict(self.request,last='2027-01-03'))
        afternoon = interval(dict(self.request,last='2027-01-03',period='pm'))
        self.assertFalse(overlaps(morning,afternoon))
        self.assertFalse(conflicts(dict(morning,state='pending',name=ADMIN),dict(self.shift,start='12:00',end='13:00')))
        for start,end in [('12:00','11:00'),('12:00','12:00'),('08:61','12:00')]:
            with self.assertRaises(ValueError):
                self.act('create',first=self.day,last=self.day,period='custom',start=start,end=end)

    def test_shift_conflicts(self):
        self.actor = self.shift['pi']
        row, = self.act('create', **self.request)
        with self.assertRaises(Overlap) as fault:
            self.store.save('initial',[self.shift])
        self.store.save('initial',[self.shift],fault.exception.version)
        self.actor = self.boss
        with self.assertRaises(Overlap):
            self.act('approve',row)
        self.actor = ADMIN
        with self.assertRaises(Overlap):
            self.act('create',**self.request)
        self.assertEqual(len(self.store.leave.read()['items']),1)

if __name__=='__main__':
    unittest.main()
