"""Server Mesh views, under Package Runner admin ACL. CSRF on browser actions."""
import json
import re
import subprocess

from django.http import HttpResponse, HttpResponseForbidden, HttpResponseNotAllowed, JsonResponse
from django.shortcuts import render, redirect
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_GET, require_POST
from .views import is_admin

HELPER = '/usr/local/sbin/agfo-server-mesh'
HEX24 = re.compile(r'^[a-f0-9]{24}$')
MAX_CHUNK = 2 * 1024 * 1024


def invoke(cmd, data=None, blob=None, timeout=20):
    command = ['sudo', '-n', HELPER, cmd]
    raw = ((json.dumps(data, separators=(',', ':')).encode() + b'\n') if data is not None else b'')
    if blob is not None:
        raw += blob
    result = subprocess.run(command, input=raw, capture_output=True, timeout=timeout)
    try:
        out = json.loads(result.stdout.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        raise RuntimeError('Server Mesh helper did not return JSON: ' + result.stderr.decode('utf-8', errors='replace')[:250])
    if result.returncode or out.get('ok') is False:
        raise RuntimeError(str(out.get('error', 'Privileged helper failed'))[:400])
    return out


def admin(request):
    return is_admin(request)


@require_GET
def mesh_home(request):
    if not admin(request):
        return HttpResponseForbidden('Administrator access required')
    state = {}
    error = ''
    try:
        state = invoke('status')
    except Exception as e:
        error = str(e)
    return render(request, 'agfoPackageRunner/mesh.html', {
        'state': state, 'jobs': state.get('jobs', []), 'message': request.session.pop('mesh_message', ''),
        'error': error, 'admin': 1,
    })


def notify(request, text):
    request.session['mesh_message'] = text[:700]
    return redirect('/package-runner/mesh/')


@csrf_protect
@require_POST
def create_pair(request):
    if not admin(request):
        return HttpResponseForbidden('Administrator access required')
    try:
        # The destination address is encoded into the single API code.
        hostname = request.get_host().strip().lower()
        if hostname.count(':') == 1:
            host, port = hostname.rsplit(':', 1)
        else:
            host, port = hostname, '443'
        if port not in ('443', '8090') or not is_valid_mesh_host(host):
            raise ValueError('Hedef paneli agfocert.net gibi bir DNS adi veya IPv4 adresi uzerinden acin.')
        result = invoke('pair-create', {'host': host, 'port': port}, timeout=25)
        state = invoke('status')
        return render(request, 'agfoPackageRunner/mesh.html', {
            'state': state, 'jobs': state.get('jobs', []),
            'api_code': result['api_code'],
            'message': 'API kodu 15 dakika geçerlidir. Yalnızca kaynak sunucudaki yöneticiye aktarın.', 'admin': 1,
        })
    except Exception as e:
        return notify(request, 'Pairing failed: ' + str(e))


def is_valid_mesh_host(host):
    """Literal ASCII FQDN or canonical dotted IPv4, never a URL or userinfo."""
    if not host or len(host) > 253 or not host.isascii():
        return False
    # Dotted IPv4 literals: reject octal-like and invalid octet spellings.
    if re.fullmatch(r'[0-9.]+', host):
        import ipaddress
        try:
            return str(ipaddress.IPv4Address(host)) == host
        except ipaddress.AddressValueError:
            return False
    labels = host.split('.')
    if len(labels) < 2:
        return False
    return all(
        1 <= len(label) <= 63 and
        re.fullmatch(r'[a-z0-9](?:[a-z0-9-]*[a-z0-9])?', label)
        for label in labels
    )


@csrf_protect
@require_POST
def pair_target(request):
    if not admin(request):
        return HttpResponseForbidden('Administrator access required')
    try:
        # One code only: the target host, port and certificate pin are embedded.
        api_code = request.POST.get('api_code', '').strip()
        if not api_code or len(api_code) > 620 or re.fullmatch(r'agfo1[0-9a-f]+', api_code.lower()) is None:
            raise ValueError('Geçerli bir AGFO Mesh API kodu girin.')
        result = invoke('pair-remote', {'api_code': api_code}, timeout=45)
        return notify(request, 'Eşleştirme başarılı: ' + result['target'])
    except Exception as e:
        return notify(request, 'Eşleştirme başarısız: ' + str(e))

@csrf_protect
@require_POST
def push(request):
    if not admin(request):
        return HttpResponseForbidden('Administrator access required')
    selected = request.POST.getlist('components')
    try:
        answer = invoke('push-start', {'components': selected})
        return notify(request, 'Transfer başlatıldı. ID: ' + answer['transfer_id'] + ' — ilerlemeyi görmek için Durumu Yenile.')
    except Exception as e:
        return notify(request, 'Transfer başlatılamadı: ' + str(e))


@require_GET
def preview(request, transfer_id):
    if not admin(request):
        return HttpResponseForbidden('Administrator access required')
    if not HEX24.fullmatch(transfer_id):
        return HttpResponse('Invalid transfer ID', status=400)
    try:
        result = invoke('preview', {'transfer_id': transfer_id}, timeout=45)
        return render(request, 'agfoPackageRunner/mesh_preview.html', {'report': result, 'admin': 1})
    except Exception as e:
        return HttpResponse('Preview unavailable: ' + str(e), status=404)


@csrf_protect
@require_POST
def activate(request):
    if not admin(request):
        return HttpResponseForbidden('Administrator access required')
    ident = request.POST.get('transfer_id', '')
    if not HEX24.fullmatch(ident):
        return HttpResponse('Invalid transfer ID', status=400)
    if request.POST.get('confirmation') != 'INSTALL_MISSING_ONLY':
        return notify(request, 'Önce onay kutusunu işaretlemelisiniz.')
    try:
        result = invoke('activate', {'transfer_id': ident, 'confirm': 'INSTALL_MISSING_ONLY'}, timeout=120)
        return notify(request, 'Dosyalar yerleştirildi: ' + str(result['files_installed']) + '. Django URL/settings ve servis etkinleştirmesi ayrıca doğrulanmalı.')
    except Exception as e:
        return notify(request, 'Yerleştirme reddedildi: ' + str(e))


@csrf_protect
@require_POST
def rollback_install(request):
    if not admin(request):
        return HttpResponseForbidden('Administrator access required')
    ident = request.POST.get('transfer_id', '')
    if not HEX24.fullmatch(ident) or request.POST.get('confirmation') != 'ROLLBACK_OWN_FILES':
        return HttpResponse('Explicit rollback confirmation required', status=400)
    try:
        result = invoke('rollback-activation', {'transfer_id': ident, 'confirm': 'ROLLBACK_OWN_FILES'}, timeout=120)
        return notify(request, 'Geri alındı: ' + str(result['files_removed']) + ' dosya.')
    except Exception as e:
        return notify(request, 'Geri alma reddedildi: ' + str(e))


def decode_pair_wire(raw, content_type):
    """Authenticate the same one-time code using a punctuation-free 120-byte body."""
    media = content_type.split(';', 1)[0].strip().lower()
    if media != 'application/vnd.agfo.mesh-pair.hex':
        raise ValueError('Unsupported Mesh pairing request')
    if len(raw) != 120 or re.fullmatch(rb'[0-9a-f]{120}', raw) is None:
        raise ValueError('Invalid compact pairing request')
    return {'code': raw[:32].decode('ascii'),
            'peer_id': raw[32:56].decode('ascii'),
            'secret': raw[56:120].decode('ascii')}


@csrf_exempt
@require_POST
def api_pair(request):
    # Never use browser session or trust proxy origin; authenticates with a one-time 128-bit code.
    if int(request.META.get('CONTENT_LENGTH', '0') or 0) > 8192:
        return JsonResponse({'error': 'Payload too large'}, status=413)
    try:
        raw = request.read(8193)
        if len(raw) > 8192:
            return JsonResponse({'error': 'Payload too large'}, status=413)
        data = decode_pair_wire(raw, request.META.get('CONTENT_TYPE', ''))
        result = invoke('pair-redeem', data)
        return JsonResponse(result)
    except Exception:
        # Do not leak whether a particular pairing code exists.
        return JsonResponse({'error': 'Pairing request rejected'}, status=403)


def request_meta(request, operation):
    return {
        'peer_id': request.META.get('HTTP_X_AGFO_MESH_PEER', ''),
        'transfer_id': request.META.get('HTTP_X_AGFO_MESH_TRANSFER', ''),
        'timestamp': request.META.get('HTTP_X_AGFO_MESH_TIMESTAMP', ''),
        'index': request.META.get('HTTP_X_AGFO_MESH_INDEX', ''),
        'digest': request.META.get('HTTP_X_AGFO_MESH_DIGEST', ''),
        'signature': request.META.get('HTTP_X_AGFO_MESH_SIGNATURE', ''),
        'operation': operation,
    }


@csrf_exempt
@require_POST
def api_chunk(request):
    length = request.META.get('CONTENT_LENGTH', '')
    if not length.isdigit() or not 0 < int(length) <= MAX_CHUNK:
        return JsonResponse({'error': 'Chunk length invalid'}, status=413)
    try:
        payload = request.read(MAX_CHUNK + 1)
        if len(payload) != int(length):
            return JsonResponse({'error': 'Truncated chunk'}, status=400)
        result = invoke('chunk', request_meta(request, 'chunk'), blob=payload, timeout=50)
        return JsonResponse(result)
    except Exception as e:
        return JsonResponse({'error': 'Chunk rejected: ' + str(e)[:130]}, status=403)


@csrf_exempt
@require_POST
def api_finalize(request):
    if int(request.META.get('CONTENT_LENGTH', '0') or 0) != 0:
        return JsonResponse({'error': 'Finalize body must be empty'}, status=400)
    try:
        result = invoke('finalize', request_meta(request, 'finalize'), timeout=25)
        return JsonResponse(result)
    except Exception as e:
        return JsonResponse({'error': 'Finalize rejected: ' + str(e)[:130]}, status=403)


@csrf_exempt
@require_POST
def api_status(request):
    if int(request.META.get('CONTENT_LENGTH', '0') or 0) != 0:
        return JsonResponse({'error': 'Unexpected body'}, status=400)
    try:
        result = invoke('remote-status', request_meta(request, 'status'))
        return JsonResponse(result)
    except Exception:
        return JsonResponse({'error': 'Not authorized'}, status=403)
