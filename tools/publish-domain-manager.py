#!/usr/bin/env python3
"""Verify a full Domain Manager archive and the reviewed main/tag release gate.

Branch publication was retired by SPEC v3. This command never calls GitHub,
creates tags, writes statuses, uploads assets or publishes a release.
"""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = 'downtownck/agfo-cyberpanel'


def verify():
    source = ROOT / 'agfo-domain-manager'
    version = (source / 'VERSION').read_text().strip()
    sys.path.insert(0, str(source))
    import package_archive
    manifest, rows = package_archive.payload(source)
    if manifest['version'] != version:
        raise RuntimeError('Yayın sürümü uyuşmuyor')
    if ('APP_VERSION=' + version + '\n') not in (source / 'install.sh').read_text():
        raise RuntimeError('Kurucu sürümü uyuşmuyor')
    name = 'agfo-domain-manager-' + version + '.zip'
    archive = ROOT / 'packages' / 'agfo-domain-manager' / name
    metadata = json.loads((ROOT / 'packages' / 'index.json').read_text())['tools']['agfo-domain-manager']['versions'][version]
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != metadata['sha256'] or archive.stat().st_size != metadata['size']:
        raise RuntimeError('Arşiv ve sürüm indeksi uyuşmuyor')
    with tempfile.TemporaryDirectory() as temporary:
        reproduced = Path(temporary) / name
        package_archive.build(source, reproduced)
        if reproduced.read_bytes() != archive.read_bytes():
            raise RuntimeError('Kaynak dosyalar teslim ZIP baytlarını üretmiyor')
    return archive, digest, manifest


def git(*arguments):
    result = subprocess.run(['git'] + list(arguments), cwd=str(ROOT), shell=False,
                            check=False, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=30)
    if result.returncode:
        raise RuntimeError('Yayın kaynağı main üzerinde doğrulanamadı')
    return result.stdout.strip()


def release_gate():
    reference = os.environ.get('GITHUB_REF', '')
    match = re.fullmatch(r'refs/tags/v(\d{4}\.\d{2}\.\d{2})(?:\.([2-9]\d*|1\d+))?', reference)
    if not match:
        raise RuntimeError('Yayın için inceleme sonrası tarih etiketi gerekli')
    datetime.datetime.strptime(match.group(1), '%Y.%m.%d')
    if os.environ.get('GITHUB_REPOSITORY') != REPOSITORY:
        raise RuntimeError('Yayın deposu doğrulanamadı')
    commit = os.environ.get('GITHUB_SHA', '')
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise RuntimeError('Yayın commit kimliği doğrulanamadı')
    actual = git('rev-parse', 'HEAD')
    if actual != commit or git('rev-parse', reference + '^{}') != actual:
        raise RuntimeError('Etiket ve çalışma kaynağı eşleşmiyor')
    git('merge-base', '--is-ancestor', actual, 'refs/remotes/origin/main')
    return reference[len('refs/tags/'):]


def publish():
    raise RuntimeError('Dal üzerinden yayın kaldırıldı. SPEC v3: Claude incelemesi, main, tarih etiketi ve release iş akışı.')


def main(arguments):
    if arguments == ['verify']:
        archive, digest, manifest = verify()
        print(archive.name + ' · SHA-256 ' + digest, flush=True)
    elif arguments == ['release-gate']:
        print('İncelenmiş yayın kaynağı: ' + release_gate(), flush=True)
    elif arguments == ['publish']:
        publish()
    else:
        raise RuntimeError('Kullanım: publish-domain-manager.py verify|release-gate')


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print('Yayın doğrulanamadı: ' + str(exc), flush=True)
        raise SystemExit(1)
