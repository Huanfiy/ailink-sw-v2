# SPDX-License-Identifier: Apache-2.0
"""Package one release build and sign the exact manifest bytes. Never publish."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from board import layout
from tools import task
from tools.build.images import app_image
from tools.build.prepare import build


def package(source, dest, version, key):
    images = json.loads((source / 'images.json').read_bytes())
    manifest = {
        'schema': 'ailink.release/1', 'board': 'ailink-v2', 'version': version,
        'layout': {
            'boot': [layout.FLASH_BASE, layout.BOOT_SIZE],
            'factory': [layout.FACTORY_BASE, layout.FACTORY_SIZE],
            'app': [layout.APP_BASE, layout.APP_SIZE],
            'fs': [layout.FS_BASE, layout.FS_SIZE],
        },
        'images': images,
    }
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / dest.name
        stage.mkdir()
        for name in ('app.bin', 'boot.bin'):
            data = (source / name).read_bytes()
            meta = images[name]
            if len(data) != meta['size'] or hashlib.sha256(data).hexdigest() != meta['sha256']:
                raise ValueError(f'{name}: does not match images.json')
            if name == 'app.bin' and data != app_image(data[layout.PAGE_SIZE:], meta['build_id']):
                raise ValueError('invalid App header or CRC')
            (stage / name).write_bytes(data)
        for name in ('LICENSE', 'NOTICE'):
            shutil.copyfile(name, stage / name)
        path = stage / 'manifest.json'
        path.write_bytes((json.dumps(manifest, indent=2) + '\n').encode())
        signature = subprocess.check_output(['openssl', 'pkeyutl', '-sign', '-rawin',
                                             '-inkey', key, '-in', path])
        if len(signature) != 64:
            raise ValueError('expected an Ed25519 signing key')
        (stage / 'manifest.sig').write_bytes(signature)
        stage.rename(dest)
    print(f"{dest}  App {images['app.bin']['build_id']}")


if __name__ == '__main__':
    with task() as (version,):
        key = Path(os.environ['AILINK_SIGNING_KEY']).resolve(strict=True)
        if not key.is_file() or key.is_relative_to(Path.cwd()):
            raise ValueError('signing key must be a file outside the checkout')
        dest = Path('build/dist') / f'ailink-{version}'
        if dest.exists():
            raise ValueError(f'{dest} already exists')
        build('release')
        package(Path('build/release'), dest, version, key)
