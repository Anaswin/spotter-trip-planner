import logging

import requests
from rest_framework.response import Response
from rest_framework.views import APIView

from planner.services import PlanError, plan_trip, search_places

logger = logging.getLogger(__name__)


class GeocodeView(APIView):
    def get(self, request):
        try:
            results = search_places(request.GET.get("q", ""), limit=5)
        except PlanError as exc:
            return Response({"error": str(exc)}, status=exc.status)
        except requests.RequestException:
            logger.exception("Geocode failed")
            return Response({"error": "Place search is unavailable."}, status=502)
        return Response({"results": results})


class PlanView(APIView):
    def post(self, request):
        try:
            result = plan_trip(request.data)
        except PlanError as exc:
            return Response({"error": str(exc)}, status=exc.status)
        except requests.RequestException:
            logger.exception("Plan request failed")
            return Response(
                {"error": "A routing or weather service failed. Try again."},
                status=502,
            )
        except Exception:
            logger.exception("Unexpected plan failure")
            return Response({"error": "Could not build this trip."}, status=500)
        return Response(result)
