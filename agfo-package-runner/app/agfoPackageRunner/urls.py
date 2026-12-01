from django.urls import path
from . import views

urlpatterns = [
    # AGFO-APP-MANAGER-V1
    path('applications/', views.applications, name='agfoRunnerApplications'),
    path('applications/<str:category>/<str:slug>/download/', views.application_download, name='agfoRunnerApplicationDownload'),
    path('applications/<str:category>/<str:slug>/', views.application_detail, name='agfoRunnerApplicationDetail'),
    path('gateway/', views.gateway_settings, name='agfoRunnerGateway'),
    path('gateway/key/', views.gateway_key_action, name='agfoRunnerGatewayKey'),
    path('api/v1/health/', views.gateway_api_health, name='agfoRunnerApiHealth'),
    path('api/v1/apps/', views.gateway_api_apps, name='agfoRunnerApiApps'),

    path(
        '',
        views.index,
        name='agfoPackageRunner'
    ),
    path(
        'upload/',
        views.upload_package,
        name='agfoPackageUpload'
    ),
    path(
        'review/<str:job>/',
        views.review,
        name='agfoPackageReview'
    ),
    path(
        'run/<str:job>/',
        views.run_package,
        name='agfoPackageRun'
    ),
]

# AGFO-SERVER-MESH-V1 — isolated subtree; do not rewrite existing urlpatterns.
from django.urls import include as _agfo_server_mesh_include
urlpatterns.append(path('mesh/', _agfo_server_mesh_include('agfoPackageRunner.mesh_urls')))
