"""Pick where to buy fuel, and how much, for the lowest total cost.

This is the "gas station problem". A known property makes it exactly solvable:
in an optimal plan, at every stop you either

* buy just enough to reach the next stop with an empty tank (when the next
  stop is cheaper), or
* fill the tank (when the next stop is not cheaper).

So the tank level on arrival at a station can only be "empty" or "full minus
the distance from the previous stop". That is a small set of states, and a
dynamic programme over (station, arrival level) finds the true optimum.

`stop_penalty` is a small cost in dollars added for every stop. It keeps the
plan practical: without it the cheapest plan can stop 20 times to save a few
cents each. It only steers the choice; it is not part of the reported cost.
Use 0 for the pure fuel-cost optimum.

The vehicle starts with an empty tank at the first station (mile 0) and
arrives with an empty tank, so gallons bought == gallons burned.
"""

from dataclasses import dataclass

from .errors import NoFeasiblePlan

EMPTY = -1  # arrival state: tank is empty
INFINITY = float("inf")


@dataclass(frozen=True)
class Candidate:
    mile: float  # distance from the start, along the route
    price: float  # USD per gallon
    ref: object = None  # anything the caller wants back


@dataclass(frozen=True)
class Purchase:
    candidate: Candidate
    gallons: float

    @property
    def cost(self):
        return self.gallons * self.candidate.price


def plan_fuel_stops(candidates, total_miles, range_miles, mpg, stop_penalty=0.0):
    """Return the cheapest list of Purchases. One candidate must be at mile 0."""
    stations = sorted(candidates, key=lambda c: c.mile)
    if not stations or stations[0].mile > 1e-6:
        raise NoFeasiblePlan("No fuel station at the start of the route.")

    n = len(stations)
    mile = [s.mile for s in stations]
    per_mile = [s.price / mpg for s in stations]  # dollars per mile driven

    # reach[i]: stations after i that a full tank bought at i can reach.
    reach = []
    last = 0
    for i in range(n):
        last = max(last, i)
        while last + 1 < n and mile[last + 1] - mile[i] <= range_miles:
            last += 1
        reach.append(range(i + 1, last + 1))

    # arrivals[j]: the stations i that may send the vehicle to j on a full tank
    # (state key i means "arrived with range_miles - (mile[j] - mile[i]) left").
    arrivals = [[EMPTY] for _ in range(n)]
    for i in range(n):
        for j in reach[i]:
            if per_mile[j] >= per_mile[i]:
                arrivals[j].append(i)

    # best[i][state] = (cost to finish from here, miles of fuel to buy, next station, next state)
    best = [dict() for _ in range(n)]
    for i in range(n - 1, -1, -1):
        to_finish = total_miles - mile[i]
        for state in arrivals[i]:
            tank = 0.0 if state == EMPTY else range_miles - (mile[i] - mile[state])
            choice = (INFINITY, 0.0, None, None)

            if to_finish <= range_miles:
                buy = max(0.0, to_finish - tank)
                cost = buy * per_mile[i] + (stop_penalty if buy > 1e-9 else 0.0)
                choice = (cost, buy, None, None)

            for j in reach[i]:
                gap = mile[j] - mile[i]
                if per_mile[j] < per_mile[i]:
                    if tank > gap:
                        continue  # would not buy anything here; pointless stop
                    buy, next_state = gap - tank, EMPTY
                else:
                    buy, next_state = range_miles - tank, i
                cost = (
                    buy * per_mile[i]
                    + (stop_penalty if buy > 1e-9 else 0.0)
                    + best[j][next_state][0]
                )
                if cost < choice[0]:
                    choice = (cost, buy, j, next_state)

            best[i][state] = choice

    if best[0][EMPTY][0] == INFINITY:
        raise NoFeasiblePlan(_gap_message(mile, total_miles, range_miles))

    purchases = []
    i, state = 0, EMPTY
    while i is not None:
        _, buy, next_i, next_state = best[i][state]
        if buy > 1e-9:
            purchases.append(Purchase(stations[i], buy / mpg))
        i, state = next_i, next_state
    return purchases


def _gap_message(mile, total_miles, range_miles):
    points = mile + [total_miles]
    for a, b in zip(points, points[1:]):
        if b - a > range_miles:
            return (
                f"No fuel station for {b - a:.0f} miles after mile {a:.0f} of the route; "
                f"the vehicle range is {range_miles:g} miles."
            )
    return "No fuel plan fits the vehicle range on this route."
