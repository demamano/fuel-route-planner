from urllib.parse import urlencode

import polyline
from django.shortcuts import render
from django.urls import reverse
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import RouteRequestSerializer
from .services.errors import PlannerError
from .services.planner import plan_trip


class RouteView(APIView):
    """GET /api/route/?start=...&finish=...   or   POST the same fields as JSON."""

    def get(self, request):
        return self._plan(request, request.query_params)

    def post(self, request):
        return self._plan(request, request.data)

    def _plan(self, request, params):
        serializer = RouteRequestSerializer(data=params)
        serializer.is_valid(raise_exception=True)
        query = serializer.validated_data

        try:
            plan = plan_trip(query["start"], query["finish"])
        except PlannerError as exc:
            return Response({"error": str(exc)}, status=exc.status_code)

        if query["geometry"] == "geojson":
            plan["route"] = {**plan["route"], "geojson": _route_geojson(plan)}
            del plan["route"]["polyline"], plan["route"]["polyline_precision"]

        map_query = urlencode({"start": query["start"], "finish": query["finish"]})
        plan["map_url"] = request.build_absolute_uri(f"{reverse('route-map')}?{map_query}")
        return Response(plan)


def route_map(request):
    """HTML page with the route and fuel stops drawn on an OpenStreetMap map."""
    serializer = RouteRequestSerializer(data=request.GET)
    if not serializer.is_valid():
        return render(request, "routing/map.html", {"error": "Add ?start=...&finish=... to the URL."}, status=400)
    try:
        plan = plan_trip(serializer.validated_data["start"], serializer.validated_data["finish"])
    except PlannerError as exc:
        return render(request, "routing/map.html", {"error": str(exc)}, status=exc.status_code)
    return render(request, "routing/map.html", {"plan": plan})


def _route_geojson(plan):
    line = polyline.decode(plan["route"]["polyline"], geojson=True)  # (lon, lat) pairs
    features = [{"type": "Feature", "properties": {"kind": "route"},
                 "geometry": {"type": "LineString", "coordinates": line}}]
    for stop in plan["stops"]:
        features.append({
            "type": "Feature",
            "properties": {"kind": "fuel_stop", **{k: v for k, v in stop.items() if k not in ("lat", "lon")}},
            "geometry": {"type": "Point", "coordinates": [stop["lon"], stop["lat"]]},
        })
    return {"type": "FeatureCollection", "features": features}
