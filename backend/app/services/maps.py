import math

import httpx

from ..config import get_settings


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


async def eta_minutes(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    """Google Distance Matrix (live traffic) when a key is set; otherwise road-distance estimate at ~25 km/h."""
    key = get_settings().google_maps_api_key
    if key:
        try:
            async with httpx.AsyncClient(timeout=5) as c:
                r = await c.get("https://maps.googleapis.com/maps/api/distancematrix/json", params={
                    "origins": f"{lat1},{lng1}", "destinations": f"{lat2},{lng2}",
                    "departure_time": "now", "key": key})
            el = r.json()["rows"][0]["elements"][0]
            if el.get("status") == "OK":
                return max(1, round((el.get("duration_in_traffic") or el["duration"])["value"] / 60))
        except Exception:  # noqa: BLE001 - fall through to the estimate
            pass
    return max(1, round(haversine_km(lat1, lng1, lat2, lng2) * 1.35 / 25 * 60))


async def estimate_travel(
    origin_lat: float | None,
    origin_lng: float | None,
    dest_lat: float | None,
    dest_lng: float | None,
) -> dict:
    """
    Computes travel estimate honestly without fabricated telemetry:
    - If origin or destination coordinates are missing -> UNAVAILABLE.
    - If Google Distance Matrix API key is configured & returns OK -> ROUTE_DISTANCE + LIVE_TRAFFIC_API eta_minutes.
    - Otherwise returns genuine Haversine STRAIGHT_LINE_DISTANCE without claiming exact road travel time.
    """
    if origin_lat is None or origin_lng is None or dest_lat is None or dest_lng is None:
        return {
            "available": False,
            "distance_type": "UNAVAILABLE",
            "eta_source": "UNAVAILABLE",
            "straight_line_km": None,
            "route_distance_km": None,
            "eta_minutes": None,
            "notice": "Real-time location or hospital coordinates are unavailable for distance calculation.",
        }

    straight_km = round(haversine_km(origin_lat, origin_lng, dest_lat, dest_lng), 2)
    key = get_settings().google_maps_api_key
    if key:
        try:
            async with httpx.AsyncClient(timeout=5) as c:
                r = await c.get(
                    "https://maps.googleapis.com/maps/api/distancematrix/json",
                    params={
                        "origins": f"{origin_lat},{origin_lng}",
                        "destinations": f"{dest_lat},{dest_lng}",
                        "departure_time": "now",
                        "key": key,
                    },
                )
            el = r.json()["rows"][0]["elements"][0]
            if el.get("status") == "OK":
                dist_m = (el.get("distance") or {}).get("value")
                dur_s = (el.get("duration_in_traffic") or el.get("duration") or {}).get("value")
                route_km = round(dist_m / 1000.0, 2) if dist_m is not None else straight_km
                minutes = max(1, round(dur_s / 60)) if dur_s is not None else None
                return {
                    "available": True,
                    "distance_type": "ROUTE_DISTANCE",
                    "eta_source": "LIVE_TRAFFIC_API" if el.get("duration_in_traffic") else "ROUTING_API",
                    "straight_line_km": straight_km,
                    "route_distance_km": route_km,
                    "eta_minutes": minutes,
                    "notice": "Road route distance and travel estimate retrieved from external routing provider.",
                }
        except Exception:  # noqa: BLE001 - fall back to honest straight-line calculation
            pass

    return {
        "available": True,
        "distance_type": "STRAIGHT_LINE_DISTANCE",
        "eta_source": "UNAVAILABLE",
        "straight_line_km": straight_km,
        "route_distance_km": None,
        "eta_minutes": None,
        "notice": "Straight-line distance computed from coordinates. Live road routing API is not configured, so exact road ETA is unavailable.",
    }
