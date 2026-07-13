"""Service registry and router.

Turns the loaded ``services.csv`` entries into the first-page picker list and
decides where selecting a service leads: a live flow (e.g. the 10x single-cell
decision tree) or the "not yet configured — contact staff" page. Adding a future
service is a data change in ``services.csv`` plus its rules, not a code change here.
"""

from genomics_cost_estimator.models import ServiceEntry


def list_services(entries: list[ServiceEntry]) -> list[ServiceEntry]:
    """Services in display order for the first-page picker."""
    return sorted(entries, key=lambda e: e.sort_order)


def get_service(entries: list[ServiceEntry], service_key: str) -> ServiceEntry | None:
    """The service with ``service_key``, or ``None`` if no such key exists."""
    return next((e for e in entries if e.service_key == service_key), None)


def is_configured(entry: ServiceEntry) -> bool:
    """True when selecting the service enters a live flow (e.g. 10x); False routes
    to the "not yet configured — contact staff" page."""
    return entry.flow != "unconfigured"
