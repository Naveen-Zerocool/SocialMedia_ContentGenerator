"""URL configuration for the contentgen project."""

from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.urls import include, path, re_path
from django.views.static import serve

admin.site.site_header = "Content Studio"
admin.site.site_title = "Content Studio"
admin.site.index_title = "Manage assets and campaigns"
# Full-width pages like the rest of the app; breadcrumbs and the top bar handle navigation.
admin.site.enable_nav_sidebar = False


@login_required
def protected_media(request, path):
    """Serve uploads and rendered files only to signed-in users."""
    return serve(request, path, document_root=settings.MEDIA_ROOT)


urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/login/", auth_views.LoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    re_path(r"^media/(?P<path>.*)$", protected_media),
    path("", include("studio.urls")),
]
