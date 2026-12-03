class PlannerError(Exception):
    """Base class; `status_code` is the HTTP status the API answers with."""

    status_code = 500


class LocationError(PlannerError):
    """A start/finish location could not be understood or is outside the USA."""

    status_code = 400


class RoutingError(PlannerError):
    """The external routing API failed or found no route."""

    status_code = 502


class NoFeasiblePlan(PlannerError):
    """There is a stretch of the route longer than the vehicle range with no station."""

    status_code = 422
