from django.urls import path

from . import views

app_name = "studio"

urlpatterns = [
    path("", views.home, name="home"),
    path("settings/timezone/", views.timezone_settings, name="timezone"),
    path("campaigns/<int:pk>/", views.campaign_detail, name="campaign_detail"),
    path("campaigns/<int:pk>/action/<slug:action>/", views.campaign_action, name="campaign_action"),
    path("campaigns/<int:pk>/status/", views.campaign_status, name="campaign_status"),
    path("campaigns/<int:pk>/day/<int:day>/", views.day_detail, name="day_detail"),
    path("outputs/<int:pk>/action/<slug:action>/", views.output_action, name="output_action"),
]
