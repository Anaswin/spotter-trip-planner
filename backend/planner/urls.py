from django.urls import path

from planner.views import GeocodeView, PlanView

urlpatterns = [
    path("geocode/", GeocodeView.as_view()),
    path("plan/", PlanView.as_view()),
]
