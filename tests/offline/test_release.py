"""Verify a local signed package with a disposable OpenSSL key, without a toolchain."""
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from board import layout
from tools.build.images import app_image
from tools.build.release import package


class Release(unittest.TestCase):
    def test_signed_package(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            key, public = root / 'key.pem', root / 'pub.pem'
            subprocess.run(['openssl', 'genpkey', '-algorithm', 'ed25519', '-out', key], check=True)
            subprocess.run(['openssl', 'pkey', '-in', key, '-pubout', '-out', public], check=True)
            ident = '0123456789abcdef'
            images = {}
            for name, data in [('boot.bin', b'test'), ('app.bin', app_image(b'app', ident))]:
                (root / name).write_bytes(data)
                images[name] = dict(build_id=ident, size=len(data), sha256=hashlib.sha256(data).hexdigest())
            (root / 'images.json').write_text(json.dumps(images))
            dest = root / 'dist'
            package(root, dest, 'v2.0.0', key)
            self.assertEqual({p.name for p in dest.iterdir()},
                             {'app.bin', 'boot.bin', 'LICENSE', 'NOTICE', 'manifest.json', 'manifest.sig'})
            manifest = dest / 'manifest.json'
            subprocess.run(['openssl', 'pkeyutl', '-verify', '-rawin', '-pubin', '-inkey', public,
                            '-in', manifest, '-sigfile', dest / 'manifest.sig'], check=True)
            self.assertEqual(json.loads(manifest.read_bytes())['layout']['app'], [layout.APP_BASE, layout.APP_SIZE])
            (root / 'boot.bin').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'images.json'):
                package(root, root / 'bad', 'v2.0.1', key)
            self.assertFalse((root / 'bad').exists())
