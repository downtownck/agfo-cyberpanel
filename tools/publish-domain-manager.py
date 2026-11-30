#!/usr/bin/env python3
"""Verify immutable ZIP bytes and publish the explicitly authorized branch release."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
BRANCH = 'feat/dm-0.6.0-mail-sablonu'
REPOSITORY = 'downtownck/agfo-cyberpanel'
VERSION = '0.6.0'
TITLE = 'AGFO Domain Manager ' + VERSION
CONTEXT = 'AGFO Domain Manager ' + VERSION


def gh(*args):
    result = subprocess.run(['gh'] + list(args), shell=False, check=False,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, timeout=120)
    if result.returncode:
        raise RuntimeError('GitHub işlemi başarısız: ' + ' '.join(args[:2]))
    return result.stdout.strip()


def status(state, description, url=None):
    commit = os.environ.get('GITHUB_SHA', '')
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise RuntimeError('Yayın commit kimliği doğrulanamadı')
    arguments = ['api', 'repos/' + REPOSITORY + '/statuses/' + commit,
                 '-f', 'state=' + state, '-f', 'context=' + CONTEXT,
                 '-f', 'description=' + description[:140]]
    if url:
        arguments.extend(['-f', 'target_url=' + url])
    gh(*arguments)


def verify():
    source = ROOT / 'agfo-domain-manager'
    sys.path.insert(0, str(source))
    import package_archive
    manifest, rows = package_archive.payload(source)
    if manifest['version'] != VERSION:
        raise RuntimeError('Yayın sürümü uyuşmuyor')
    if ('APP_VERSION=' + VERSION + '\n') not in (source / 'install.sh').read_text():
        raise RuntimeError('Kurucu sürümü uyuşmuyor')
    name = 'agfo-domain-manager-' + VERSION + '.zip'
    archive = ROOT / 'packages' / 'agfo-domain-manager' / name
    metadata = json.loads((ROOT / 'packages' / 'index.json').read_text())['tools']['agfo-domain-manager']['versions'][VERSION]
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != metadata['sha256'] or archive.stat().st_size != metadata['size']:
        raise RuntimeError('Arşiv ve sürüm indeksi uyuşmuyor')
    with tempfile.TemporaryDirectory() as temporary:
        reproduced = Path(temporary) / name
        package_archive.build(source, reproduced)
        if reproduced.read_bytes() != archive.read_bytes():
            raise RuntimeError('Kaynak dosyalar teslim ZIP baytlarını üretmiyor')
    return archive, digest, manifest


def releases():
    found = []
    for page in range(1, 11):
        values = json.loads(gh('api', 'repos/' + REPOSITORY + '/releases?per_page=100&page=' + str(page)))
        if not isinstance(values, list):
            raise RuntimeError('Yayın listesi doğrulanamadı')
        found.extend(values)
        if len(values) < 100:
            return found
    raise RuntimeError('Yayın listesi sınırı aşıldı')


def _published(tag, archive):
    # Draft views can contain a temporary untagged-* page URL. Read the public
    # release again after publication rather than reusing draft metadata.
    release = json.loads(gh('api', 'repos/' + REPOSITORY + '/releases/tags/' + quote(tag, safe='')))
    if not isinstance(release, dict) or release.get('draft') is not False or release.get('tag_name') != tag:
        raise RuntimeError('Yayımlanmış sürümün etiketi ve görünürlüğü doğrulanamadı')
    assets = [asset for asset in release.get('assets', []) if asset.get('name') == archive.name]
    if len(assets) != 1 or assets[0].get('size') != archive.stat().st_size:
        raise RuntimeError('Yayımlanmış sürümün arşivi doğrulanamadı')
    release_url = release.get('html_url')
    download_url = assets[0].get('browser_download_url')
    base = 'https://github.com/' + REPOSITORY + '/releases/'
    encoded_tag = quote(tag, safe='')
    if (release_url != base + 'tag/' + encoded_tag or
            download_url != base + 'download/' + encoded_tag + '/' + quote(archive.name, safe='')):
        raise RuntimeError('Yayımlanmış sürümün kalıcı bağlantıları doğrulanamadı')
    return tag, release_url, download_url


def _existing(archive, digest):
    matches = []
    for release in releases():
        assets = [item for item in release.get('assets', []) if item.get('name') == archive.name]
        if not assets:
            continue
        if len(assets) != 1:
            raise RuntimeError('Aynı sürümde birden fazla arşiv var')
        with tempfile.TemporaryDirectory() as temporary:
            gh('release', 'download', release['tag_name'], '--repo', REPOSITORY,
               '--pattern', archive.name, '--dir', temporary)
            if hashlib.sha256((Path(temporary) / archive.name).read_bytes()).hexdigest() != digest:
                raise RuntimeError('Aynı sürümün yayımlanmış baytları farklı; üzerine yazılmadı')
        matches.append((release, assets[0]))
    # Check every matching version before reusing or publishing any of them.
    # An earlier correct release must not hide a conflicting later archive.
    if not matches:
        return None
    release, asset = next(((item, asset) for item, asset in matches if not item.get('draft')),
                          matches[0])
    if release.get('draft'):
        if (release.get('name') != TITLE or
                release.get('target_commitish') != os.environ.get('GITHUB_SHA') or
                len(release.get('assets', [])) != 1):
            raise RuntimeError('Önceki taslak bu yayın işlemine ait değil; değiştirilmedi')
        gh('release', 'edit', release['tag_name'], '--repo', REPOSITORY, '--draft=false', '--latest=false')
    return _published(release['tag_name'], archive)


def publish():
    if (os.environ.get('GITHUB_ACTIONS') != 'true' or
            os.environ.get('GITHUB_REPOSITORY') != REPOSITORY or
            os.environ.get('GITHUB_REF') != 'refs/heads/' + BRANCH):
        raise RuntimeError('Yalnızca yetkilendirilmiş dalın yayın iş akışı kullanılabilir')
    if not re.fullmatch(r'[0-9a-f]{40}', os.environ.get('GITHUB_SHA', '')):
        raise RuntimeError('Yayın commit kimliği doğrulanamadı')
    archive, digest, manifest = verify()
    existing = _existing(archive, digest)
    if existing:
        tag, release_url, download_url = existing
    else:
        date = datetime.date.fromisoformat(manifest['date']).strftime('%Y.%m.%d')
        prefix = 'v' + date
        refs = json.loads(gh('api', 'repos/' + REPOSITORY + '/git/matching-refs/tags/' + prefix))
        tags = {item['ref'].rsplit('/', 1)[-1] for item in refs}
        tag, number = prefix, 2
        while tag in tags:
            tag = prefix + '.' + str(number); number += 1
        notes = ROOT / 'agfo-domain-manager' / 'docs' / '0.6.0-delivery.md'
        # Draft until the verified full ZIP is uploaded; no empty public release.
        gh('release', 'create', tag, str(archive), '--repo', REPOSITORY,
           '--target', os.environ['GITHUB_SHA'], '--title', TITLE,
           '--notes-file', str(notes), '--draft', '--latest=false')
        proof = json.loads(gh('release', 'view', tag, '--repo', REPOSITORY, '--json', 'assets,url'))
        assets = [item for item in proof['assets'] if item['name'] == archive.name]
        if len(assets) != 1 or assets[0]['size'] != archive.stat().st_size:
            raise RuntimeError('Yüklenen arşiv doğrulanamadı; yayın taslak bırakıldı')
        with tempfile.TemporaryDirectory() as temporary:
            gh('release', 'download', tag, '--repo', REPOSITORY, '--pattern', archive.name, '--dir', temporary)
            actual = hashlib.sha256((Path(temporary) / archive.name).read_bytes()).hexdigest()
            if actual != digest:
                raise RuntimeError('Yüklenen arşivin SHA-256 değeri uyuşmuyor; yayın taslak bırakıldı')
        gh('release', 'edit', tag, '--repo', REPOSITORY, '--draft=false', '--latest=false')
        tag, release_url, download_url = _published(tag, archive)
    status('success', 'ZIP yayımlandı; SHA-256 ' + digest, release_url)
    print(json.dumps({'tag': tag, 'release_url': release_url, 'download_url': download_url,
                      'sha256': digest}, ensure_ascii=False), flush=True)
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a', encoding='utf-8') as handle:
            handle.write('## ' + TITLE + '\n\n[' + archive.name + '](' + download_url + ')\n\nSHA-256: `' + digest + '`\n')


if __name__ == '__main__':
    try:
        arguments = sys.argv[1:]
        if arguments == ['verify']:
            archive, digest, manifest = verify()
            print(archive.name + ' · SHA-256 ' + digest)
        elif arguments == ['pending']:
            status('pending', 'Python 3.8, paket ve gerileme kontrolleri çalışıyor')
        elif arguments == ['failed']:
            status('failure', 'Yayın kontrolleri tamamlanamadı; Actions günlüğünü inceleyin')
        elif arguments == ['publish']:
            publish()
        else:
            raise RuntimeError('Kullanım: publish-domain-manager.py verify|pending|failed|publish')
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print('Yayın tamamlanamadı: ' + str(exc), flush=True)
        raise SystemExit(1)
