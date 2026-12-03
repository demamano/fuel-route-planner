from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=200, help_text="'City, ST', 'lat,lon' or an address")
    finish = serializers.CharField(max_length=200, help_text="'City, ST', 'lat,lon' or an address")
    geometry = serializers.ChoiceField(
        choices=["polyline", "geojson"],
        default="polyline",
        help_text="How to return the route line. 'polyline' is smaller and faster.",
    )
