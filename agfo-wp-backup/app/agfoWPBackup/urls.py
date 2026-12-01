from django.urls import path
from . import views
urlpatterns=[
 path('',views.dashboard,name='agfoWPBackupDashboard'),
 path('site/<str:domain>/',views.site_detail,name='agfoWPBackupSite'),
 path('site/<str:domain>/create/',views.create_backup,name='agfoWPBackupCreate'),
 path('site/<str:domain>/backup/<str:backup_id>/',views.backup_detail,name='agfoWPBackupDetail'),
 path('site/<str:domain>/backup/<str:backup_id>/restore/',views.restore_backup,name='agfoWPBackupRestore'),
]
