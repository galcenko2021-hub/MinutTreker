import hashlib
import tempfile
import unittest
from pathlib import Path
from minuttreker.updates import select_release, download


class Response:
    def __init__(self, content=b'', code=200, location=''):
        self.content, self.status_code = content, code
        self.headers = {'Location': location}
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def close(self): pass
    def iter_content(self, size): yield self.content


class Session:
    def __init__(self, *responses): self.responses = list(responses); self.calls = []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs)); return self.responses.pop(0)


class UpdatesTest(unittest.TestCase):
    def test_numeric_version_and_platform(self):
        releases = [dict(tag_name='v1.9', draft=False, assets=[dict(name='MinutTreker-Windows.exe',state='uploaded')]),
                    dict(tag_name='v1.10', draft=False, assets=[dict(name='MinutTreker-Windows.exe',state='uploaded')]),
                    dict(tag_name='v99.0', draft=True, assets=[])]
        self.assertEqual(select_release(releases, '1.8')[0]['tag_name'], 'v1.10')
        self.assertIsNone(select_release(releases, '1.10'))
        self.assertIsNone(select_release(releases, '1.8', 'MinutTreker-Android.apk'))

    def test_download_verification_and_redirect(self):
        content = b'checked application bytes'
        asset = dict(id=1, size=len(content), digest='sha256:'+hashlib.sha256(content).hexdigest())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'update.exe'
            s = Session(Response(code=302, location='https://release-assets.githubusercontent.com/file'), Response(content))
            download(s, asset, path, lambda p: None)
            self.assertEqual(path.read_bytes(), content)
            self.assertNotIn('Authorization', s.calls[1][1].get('headers', {}))
            with self.assertRaises(ValueError):
                download(Session(Response(b'x'*len(content))), asset, path, lambda p: None)
            self.assertEqual(path.read_bytes(), content)  # повреждённое скачивание не заменяет проверенный файл
            self.assertFalse(path.with_suffix('.part').exists())
            with self.assertRaises(ValueError):
                download(Session(Response(code=302, location='https://example.org/file')), asset, path, lambda p: None)
