from django.urls import path
from . import mesh_views as v

urlpatterns = [
    path('', v.mesh_home, name='agfoServerMesh'),
    path('pair-create/', v.create_pair, name='agfoServerMeshPairCreate'),
    path('pair-target/', v.pair_target, name='agfoServerMeshPairTarget'),
    path('push/', v.push, name='agfoServerMeshPush'),
    path('activate/', v.activate, name='agfoServerMeshActivate'),
    path('preview/<str:transfer_id>/', v.preview, name='agfoServerMeshPreview'),
    path('rollback/', v.rollback_install, name='agfoServerMeshRollback'),
    path('api/pair/', v.api_pair, name='agfoServerMeshApiPair'),
    path('api/chunk/', v.api_chunk, name='agfoServerMeshApiChunk'),
    path('api/finalize/', v.api_finalize, name='agfoServerMeshApiFinalize'),
    path('api/status/', v.api_status, name='agfoServerMeshApiStatus'),
]
