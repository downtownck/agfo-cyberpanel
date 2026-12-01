from pathlib import Path

import hashlib
import json
import re
import subprocess
import uuid
import zipfile

from django.http import (
    HttpResponse,
    HttpResponseForbidden,
)

from django.shortcuts import (
    redirect,
    render,
)

from plogical.acl import ACLManager


BASE = Path(
    "/var/lib/agfo-package-runner"
)

INBOX = BASE / "inbox"
LOGS = BASE / "logs"
RESULTS = BASE / "results"

HELPER = (
    "/usr/local/sbin/"
    "agfo-package-runner-exec"
)

MAX_SIZE = 25 * 1024 * 1024


def is_admin(request):

    uid = request.session.get(
        "userID"
    )

    if not uid:
        return False

    try:
        acl = ACLManager.loadedACL(
            uid
        )

        return bool(
            acl
            and int(
                acl.get(
                    "admin",
                    0
                )
            ) == 1
        )

    except Exception:
        return False


def valid_job(job):

    return bool(
        re.fullmatch(
            r"[a-f0-9]{32}",
            job or "",
        )
    )


def sha256_file(path):

    h = hashlib.sha256()

    with path.open("rb") as f:

        for block in iter(
            lambda: f.read(
                1024 * 1024
            ),
            b"",
        ):
            h.update(block)

    return h.hexdigest()


def metadata(job):

    path = (
        INBOX
        / job
        / "metadata.json"
    )

    if not path.is_file():
        return None

    try:
        return json.loads(
            path.read_text()
        )
    except Exception:
        return None


def package_preview(path):

    warnings = []

    patterns = {
        "rm -rf": "Recursive deletion",
        "apt-get": "APT package operation",
        "systemctl": "System service modification",
        "docker": "Docker operation",
        "sudo": "Privilege command",
        "/etc/": "System configuration modification",
        "/usr/local/": "System installation path",
    }

    text = ""

    try:

        if path.suffix.lower() == ".sh":

            text = path.read_text(
                encoding="utf-8",
                errors="replace",
            )[:16000]

        elif path.suffix.lower() == ".zip":

            with zipfile.ZipFile(
                path
            ) as z:

                names = z.namelist()

                text = (
                    "ZIP CONTENTS\n\n"
                    + "\n".join(
                        names[:150]
                    )
                )

                candidates = [
                    n
                    for n in names
                    if n.endswith(
                        (
                            "install.sh",
                            "upgrade.sh",
                            "run.sh",
                        )
                    )
                ]

                if candidates:

                    script = z.read(
                        candidates[0]
                    ).decode(
                        "utf-8",
                        errors="replace",
                    )

                    text += (
                        "\n\nENTRY SCRIPT: "
                        + candidates[0]
                        + "\n\n"
                        + script[:12000]
                    )

    except Exception as exc:

        text = (
            "Preview error: "
            + str(exc)
        )

    lower = text.lower()

    for needle, title in patterns.items():

        if needle.lower() in lower:
            warnings.append(
                title
            )

    return text, warnings


def index(request):

    if not is_admin(request):

        return HttpResponseForbidden(
            "Administrator access required."
        )

    jobs = []

    try:

        dirs = sorted(
            (
                p
                for p in INBOX.iterdir()
                if p.is_dir()
            ),
            key=lambda p:
                p.stat().st_mtime,
            reverse=True,
        )[:20]

        for item in dirs:

            meta = metadata(
                item.name
            )

            if not meta:
                continue

            exitfile = (
                RESULTS
                / (
                    item.name
                    + ".exit"
                )
            )

            logfile = (
                LOGS
                / (
                    item.name
                    + ".log"
                )
            )

            status = "Ready"

            if exitfile.is_file():

                code = (
                    exitfile
                    .read_text()
                    .strip()
                )

                status = (
                    "Completed"
                    if code == "0"
                    else "Failed"
                )

            elif logfile.is_file():

                status = "Running"

            jobs.append({
                "id": item.name,
                "name": meta.get(
                    "name",
                    ""
                ),
                "status": status,
            })

    except Exception:
        pass

    return render(
        request,
        "agfoPackageRunner/index.html",
        {
            "jobs": jobs,
            "admin": 1,
        },
    )


def upload_package(request):

    if not is_admin(request):

        return HttpResponseForbidden(
            "Administrator access required."
        )

    if request.method != "POST":

        return HttpResponse(
            "POST required.",
            status=405,
        )

    upload = request.FILES.get(
        "package"
    )

    if not upload:

        return HttpResponse(
            "No package uploaded.",
            status=400,
        )

    original = Path(
        upload.name
    ).name

    suffix = Path(
        original
    ).suffix.lower()

    if suffix not in (
        ".sh",
        ".zip",
    ):

        return HttpResponse(
            "Only .sh and .zip packages are accepted.",
            status=400,
        )

    if upload.size > MAX_SIZE:

        return HttpResponse(
            "Package exceeds 25 MB.",
            status=400,
        )

    job = uuid.uuid4().hex

    jobdir = (
        INBOX
        / job
    )

    jobdir.mkdir(
        parents=True,
        exist_ok=False,
    )

    target = (
        jobdir
        / (
            "package"
            + suffix
        )
    )

    with target.open(
        "wb"
    ) as f:

        for chunk in upload.chunks():
            f.write(chunk)

    digest = sha256_file(
        target
    )

    meta = {
        "name": original,
        "sha256": digest,
        "size": upload.size,
        "type": suffix,
    }

    (
        jobdir
        / "metadata.json"
    ).write_text(
        json.dumps(
            meta,
            indent=2,
        )
    )

    return redirect(
        "/package-runner/review/"
        + job
        + "/"
    )


def review(
    request,
    job
):

    if not is_admin(request):

        return HttpResponseForbidden(
            "Administrator access required."
        )

    if not valid_job(job):

        return HttpResponse(
            "Invalid job.",
            status=400,
        )

    meta = metadata(job)

    if not meta:

        return HttpResponse(
            "Job not found.",
            status=404,
        )

    package = next(
        (
            p
            for p in (
                INBOX
                / job
            ).iterdir()
            if p.suffix.lower()
            in (
                ".sh",
                ".zip",
            )
        ),
        None,
    )

    if not package:

        return HttpResponse(
            "Package missing.",
            status=404,
        )

    preview, warnings = (
        package_preview(
            package
        )
    )

    logfile = (
        LOGS
        / (
            job
            + ".log"
        )
    )

    exitfile = (
        RESULTS
        / (
            job
            + ".exit"
        )
    )

    log = ""

    if logfile.is_file():

        log = logfile.read_text(
            encoding="utf-8",
            errors="replace",
        )[-30000:]

    status = "Ready"
    exit_code = None

    if exitfile.is_file():

        exit_code = (
            exitfile
            .read_text()
            .strip()
        )

        status = (
            "Completed"
            if exit_code == "0"
            else "Failed"
        )

    elif logfile.is_file():

        status = "Running"

    return render(
        request,
        "agfoPackageRunner/review.html",
        {
            "job": job,
            "meta": meta,
            "preview": preview,
            "warnings": warnings,
            "status": status,
            "exit_code": exit_code,
            "log": log,
            "admin": 1,
        },
    )


def run_package(
    request,
    job
):

    if not is_admin(request):

        return HttpResponseForbidden(
            "Administrator access required."
        )

    if request.method != "POST":

        return HttpResponse(
            "POST required.",
            status=405,
        )

    if not valid_job(job):

        return HttpResponse(
            "Invalid job.",
            status=400,
        )

    meta = metadata(job)

    if not meta:

        return HttpResponse(
            "Job not found.",
            status=404,
        )

    if request.POST.get(
        "confirm"
    ) != "YES":

        return HttpResponse(
            "Explicit confirmation required.",
            status=400,
        )

    result = subprocess.run(
        [
            "sudo",
            "-n",
            HELPER,
            "queue",
            job,
            meta["sha256"],
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )

    if result.returncode != 0:

        return HttpResponse(
            "Queue failed:\n"
            + result.stdout
            + result.stderr,
            status=500,
            content_type="text/plain",
        )

    return redirect(
        "/package-runner/review/"
        + job
        + "/"
    )


# AGFO-APP-MANAGER-V1: additive routes, existing upload/run flow is unchanged.
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.csrf import csrf_protect
from . import app_registry, ai_gateway, app_export


@never_cache
@require_GET
def applications(request):
    if not is_admin(request):
        return HttpResponseForbidden('Administrator access required.')
    apps = app_registry.inventory()
    q = (request.GET.get('q') or '').strip().casefold()[:80]
    kind = (request.GET.get('kind') or 'all').strip()
    if q:
        apps = [a for a in apps if q in (a['name'] + ' ' + a['slug'] + ' ' + a['kind']).casefold()]
    if kind in ('CyberPanel', 'systemd', 'Docker', 'Standalone'):
        apps = [a for a in apps if a['kind'] == kind]
    return render(request, 'agfoPackageRunner/applications.html', {
        'apps': apps,
        'total': len(apps),
        'query': request.GET.get('q', '')[:80],
        'selected_kind': kind,
        'gateway_enabled': ai_gateway.enabled(),
        'admin': 1,
    })


@never_cache
@require_GET
def application_detail(request, category, slug):
    if not is_admin(request):
        return HttpResponseForbidden('Administrator access required.')
    app = app_registry.find_app(category + ':' + slug)
    if app is None:
        return HttpResponse('Unknown managed application.', status=404)
    return render(request, 'agfoPackageRunner/application_detail.html', {'app': app, 'admin': 1})


@never_cache
@require_GET
def application_download(request, category, slug):
    # Session-only administrator operation; never exposed through the AI API.
    if not is_admin(request):
        return HttpResponseForbidden('Administrator access required.')
    app = app_registry.find_app(category + ':' + slug)
    if app is None:
        return HttpResponse('Unknown application.', status=404)
    if app['kind'] not in ('CyberPanel', 'Docker', 'Standalone'):
        return HttpResponse('Complete source ZIP is not available for this service unit.', status=400)
    try:
        archive = app_export.build_source_zip(app)
    except app_export.ExportLimitError as exc:
        return HttpResponse(str(exc), status=413)
    except (OSError, ValueError) as exc:
        # Do not leak server filesystem errors into the browser.
        return HttpResponse('Export could not be completed. Check application files and permissions.', status=503)
    from django.http import FileResponse
    response = FileResponse(archive, as_attachment=True,
                            filename=app['slug'] + '-source.zip',
                            content_type='application/zip')
    response['Cache-Control'] = 'private, no-store, max-age=0'
    response['Pragma'] = 'no-cache'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@never_cache
@require_GET
def gateway_settings(request):
    if not is_admin(request):
        return HttpResponseForbidden('Administrator access required.')
    return render(request, 'agfoPackageRunner/gateway.html', {
        'enabled': ai_gateway.enabled(), 'admin': 1,
    })


@never_cache
@csrf_protect
@require_POST
def gateway_key_action(request):
    if not is_admin(request):
        return HttpResponseForbidden('Administrator access required.')
    action = request.POST.get('action', '')
    if action not in ('issue', 'revoke'):
        return HttpResponse('Invalid action', status=400)
    try:
        key = ai_gateway.create_key() if action == 'issue' else None
        if action == 'revoke':
            ai_gateway.revoke_key()
    except OSError:
        return HttpResponse('Gateway key storage unavailable. No change applied.', status=503)
    return render(request, 'agfoPackageRunner/gateway.html', {
        'enabled': ai_gateway.enabled(), 'new_key': key, 'admin': 1,
    })


def _read_api_auth(request):
    # Never allow session cookies to grant access to this API.
    if not request.is_secure():
        return False
    value = request.headers.get('Authorization', '')
    if not value.startswith('Bearer ') or len(value) > 200:
        return False
    return ai_gateway.authorized(value[7:])


@never_cache
@require_GET
def gateway_api_health(request):
    if not _read_api_auth(request):
        return JsonResponse({'ok': False, 'error': 'Unauthorized'}, status=401)
    return JsonResponse({'ok': True, 'api': 'agfo-app-manager/v1', 'mode': 'read-only'})


@never_cache
@require_GET
def gateway_api_apps(request):
    if not _read_api_auth(request):
        return JsonResponse({'ok': False, 'error': 'Unauthorized'}, status=401)
    apps = app_registry.inventory()
    return JsonResponse({'ok': True, 'count': len(apps), 'apps': apps})
