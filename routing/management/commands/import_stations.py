"""Load the fuel price CSV into the database, adding coordinates to each station.

The price list only has city and state, so each station is placed at its city's
coordinates using a bundled US cities file. This happens once, offline, so no
geocoding API is called when serving requests.
"""

import csv
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from routing.models import FuelStation
from routing.services.geocoding import city_index


class Command(BaseCommand):
    help = "Import fuel stations from the price CSV (replaces existing rows)."

    def add_arguments(self, parser):
        parser.add_argument("--csv", default=str(settings.FUEL_PRICES_CSV))

    def handle(self, *args, **options):
        cities = city_index()
        stations = {}
        not_us = unmatched = 0

        with open(options["csv"], newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                state = row["State"].strip().upper()
                city = " ".join(row["City"].split())
                coords = cities.lookup(city, state)
                if coords is None:
                    if cities.is_us_state(state):
                        unmatched += 1
                    else:
                        not_us += 1  # Canadian provinces
                    continue

                opis_id = int(row["OPIS Truckstop ID"])
                price = Decimal(row["Retail Price"])
                known = stations.get(opis_id)
                # The same stop can be listed several times; keep its lowest price.
                if known is None or price < known.price:
                    stations[opis_id] = FuelStation(
                        opis_id=opis_id,
                        name=" ".join(row["Truckstop Name"].split()),
                        address=" ".join(row["Address"].split()),
                        city=city,
                        state=state,
                        price=price,
                        latitude=coords[0],
                        longitude=coords[1],
                    )

        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(stations.values(), batch_size=1000)

        self.stdout.write(
            self.style.SUCCESS(
                f"Imported {len(stations)} stations "
                f"(skipped rows: {not_us} outside the USA, {unmatched} with unknown city)."
            )
        )
