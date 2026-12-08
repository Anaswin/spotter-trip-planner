from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404
from django.urls import include, path, re_path


def frontend(request, asset_path=""):
    root = Path(settings.FRONTEND_DIST)
    if not root.exists():
        raise Http404("Frontend build is not present. Run the Vite dev server.")
    relative = Path(asset_path)
    if asset_path and (root / relative).is_file():
        return FileResponse(open(root / relative, "rb"))
    index = root / "index.html"
    if not index.is_file():
        raise Http404("Frontend build is missing index.html.")
    return FileResponse(open(index, "rb"))


urlpatterns = [
    path("api/", include("planner.urls")),
    re_path(r"^(?P<asset_path>.*)$", frontend),
]
