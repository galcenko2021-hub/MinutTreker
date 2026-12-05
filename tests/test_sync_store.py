import tempfile
import unittest
from pathlib import Path
from minuttreker.sync_store import SyncStore


class SyncStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'sync.db'
        self.store = SyncStore(self.path)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_retry_and_late_delivery(self):
        event = dict(event_id='one', start=100, end=120, source='session')
        self.store.upload('user', 'phone', [event])
        cursor = self.store.changes('user')[-1]['cursor']
        self.store.upload('user', 'phone', [{**event, 'end': 160}])
        self.store.upload('user', 'phone', [event])
        rows = self.store.changes('user', cursor)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['end'] - rows[0]['start'], 60)
        self.assertEqual(self.store.changes('someone_else'), [])
        self.store.close()
        self.store = SyncStore(self.path)
        self.assertEqual(len(self.store.changes('user')), 1)

    def test_devices_and_atomic_validation(self):
        event = dict(event_id='one', start=100, end=120)
        for device in ('phone', 'pc'):
            self.store.upload('user', device, [event])
        self.assertEqual(len(self.store.changes('user')), 2)
        with self.assertRaises(ValueError):
            self.store.upload('user', 'phone', [{**event, 'end': 150}, {**event, 'start': 99}])
        self.assertEqual(self.store.changes('user')[0]['end'], 120)
        with self.assertRaises(ValueError):
            self.store.upload('user', 'phone', [{**event, 'end': float('nan')}])
