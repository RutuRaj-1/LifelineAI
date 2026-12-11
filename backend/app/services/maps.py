from datetime import datetime, timezone
import math

import httpx

from ..config import get_settings


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def _decode_geojson_points(geometry: dict | None) -> list[list[float]] | None:
    if not isinstance(geometry, dict):
        return None
    gtype = geometry.get("type")
    coords = geometry.get("coordinates") or []
    pts: list[list[float]] = []
    if gtype == "LineString":
        for c in coords:
            if isinstance(c, (list, tuple)) and len(c) >= 2:
                pts.append([round(float(c[1]), 6), round(float(c[0]), 6)])
    elif gtype == "MultiLineString":
        for seg in coords:
            for c in seg or []:
                if isinstance(c, (list, tuple)) and len(c) >= 2:
                    pts.append([round(float(c[1]), 6), round(float(c[0]), 6)])
    return pts if len(pts) >= 2 else None


async def _geoapify_route_detail(
    origin_lat: float,
    origin_lng: float,
    dest_lat: float,
    dest_lng: float,
    api_key: str,
) -> tuple[float | None, int | None, list[list[float]] | None, str | None]:
    """Queries Geoapify Routing API using strictly anonymous coordinate waypoints."""
    async with httpx.AsyncClient(timeout=6.0) as c:
        r = await c.get(
            "https://api.geoapify.com/v1/routing",
            params={
                "waypoints": f"{origin_lat},{origin_lng}|{dest_lat},{dest_lng}",
                "mode": "drive",
                "apiKey": api_key,
            },
        )
    if r.status_code != 200:
        return None, None, None, f"Geoapify routing HTTP {r.status_code}"
    data = r.json()
    feat = (data.get("features") or [{}])[0] or {}
    props = feat.get("properties") or {}
    dist_m = props.get("distance")
    dur_s = props.get("time")
    if dist_m is None or dur_s is None:
        return None, None, None, "Geoapify routing response missing distance or duration"
    geom = _decode_geojson_points(feat.get("geometry"))
    return round(float(dist_m) / 1000.0, 2), max(1, round(float(dur_s) / 60.0)), geom, None


async def _geoapify_route(
    origin_lat: float,
    origin_lng: float,
    dest_lat: float,
    dest_lng: float,
    api_key: str,
) -> tuple[float | None, int | None]:
    km, mins, _, _ = await _geoapify_route_detail(origin_lat, origin_lng, dest_lat, dest_lng, api_key)
    return km, mins


async def _osrm_route_detail(
    origin_lat: float,
    origin_lng: float,
    dest_lat: float,
    dest_lng: float,
    base_url: str,
) -> tuple[float | None, int | None, list[list[float]] | None, str | None]:
    """Queries configurable OSRM deployment with coordinates only (never PHI)."""
    clean_base = base_url.rstrip("/")
    url = f"{clean_base}/route/v1/driving/{origin_lng},{origin_lat};{dest_lng},{dest_lat}"
    async with httpx.AsyncClient(timeout=6.0) as c:
        r = await c.get(url, params={"overview": "full", "geometries": "geojson"})
    if r.status_code != 200:
        return None, None, None, f"OSRM routing HTTP {r.status_code}"
    data = r.json()
    routes = data.get("routes") or []
    if data.get("code") != "Ok" or not routes:
        return None, None, None, data.get("message") or "No OSRM route available"
    rt = routes[0]
    dist_m = rt.get("distance")
    dur_s = rt.get("duration")
    if dist_m is None or dur_s is None:
        return None, None, None, "OSRM response missing distance or duration"
    geom = _decode_geojson_points(rt.get("geometry"))
    return round(float(dist_m) / 1000.0, 2), max(1, round(float(dur_s) / 60.0)), geom, None


async def geocode_address(query: str) -> dict | None:
    """Resolves a free-text address via Geoapify Geocoding API when configured; otherwise returns None."""
    clean = (query or "").strip()
    if len(clean) < 3:
        return None
    geo_key = get_settings().geoapify_api_key.strip()
    if not geo_key:
        return None
    try:
        async with httpx.AsyncClient(timeout=6.0) as c:
            r = await c.get(
                "https://api.geoapify.com/v1/geocode/search",
                params={"text": clean, "limit": 1, "apiKey": geo_key},
            )
        if r.status_code != 200:
            return None
        feats = r.json().get("features") or []
        if not feats:
            return None
        props = feats[0].get("properties") or {}
        lat = props.get("lat")
        lng = props.get("lon")
        if lat is None or lng is None:
            return None
        return {
            "available": True,
            "provider": "GEOAPIFY_GEOCODING",
            "lat": float(lat),
            "lng": float(lng),
            "formatted": props.get("formatted"),
            "city": props.get("city"),
            "state": props.get("state"),
            "postcode": props.get("postcode"),
            "country": props.get("country"),
        }
    except Exception:  # noqa: BLE001 - honest unavailable fallback
        return None


async def eta_minutes(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    """Geoapify Routing (preferred) or Google Distance Matrix when configured; else ~25 km/h estimate."""
    s = get_settings()
    geo_key = s.geoapify_api_key.strip()
    if geo_key:
        try:
            _, mins = await _geoapify_route(lat1, lng1, lat2, lng2, geo_key)
            if mins is not None:
                return mins
        except Exception:  # noqa: BLE001
            pass

    g_key = s.google_maps_api_key.strip()
    if g_key:
        try:
            async with httpx.AsyncClient(timeout=5) as c:
                r = await c.get(
                    "https://maps.googleapis.com/maps/api/distancematrix/json",
                    params={
                        "origins": f"{lat1},{lng1}",
                        "destinations": f"{lat2},{lng2}",
                        "departure_time": "now",
                        "key": g_key,
                    },
                )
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
    - If Geoapify Routing API key is configured & succeeds -> ROUTE_DISTANCE + GEOAPIFY_ROUTING eta_minutes.
    - Else if Google Distance Matrix API key is configured & returns OK -> ROUTE_DISTANCE + LIVE_TRAFFIC_API/ROUTING_API.
    - Otherwise returns genuine Haversine STRAIGHT_LINE_DISTANCE without claiming exact road travel time.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    if origin_lat is None or origin_lng is None or dest_lat is None or dest_lng is None:
        return {
            "available": False,
            "distance_type": "UNAVAILABLE",
            "eta_source": "UNAVAILABLE",
            "routing_provider": "UNAVAILABLE",
            "straight_line_km": None,
            "route_distance_km": None,
            "eta_minutes": None,
            "route_geometry": None,
            "calculated_at": now_iso,
            "route_error": None,
            "notice": "Real-time location or hospital coordinates are unavailable for distance calculation.",
        }

    straight_km = round(haversine_km(origin_lat, origin_lng, dest_lat, dest_lng), 2)
    s = get_settings()
    route_errors: list[str] = []

    geo_key = s.geoapify_api_key.strip()
    if geo_key:
        try:
            route_km, minutes, geom, err = await _geoapify_route_detail(origin_lat, origin_lng, dest_lat, dest_lng, geo_key)
            if route_km is not None and minutes is not None:
                return {
                    "available": True,
                    "distance_type": "ROUTE_DISTANCE",
                    "eta_source": "GEOAPIFY_ROUTING",
                    "routing_provider": "Geoapify Routing",
                    "straight_line_km": straight_km,
                    "route_distance_km": route_km,
                    "eta_minutes": minutes,
                    "route_geometry": geom,
                    "calculated_at": now_iso,
                    "route_error": None,
                    "notice": "Road route distance and estimated travel time retrieved from Geoapify Routing (not live traffic-guaranteed).",
                }
            if err:
                route_errors.append(err)
        except Exception as exc:  # noqa: BLE001 - fall back to OSRM/Google/straight-line calculation
            route_errors.append(f"Geoapify routing failed ({type(exc).__name__})")

    osrm_url = getattr(s, "osrm_base_url", "").strip()
    if osrm_url:
        try:
            route_km, minutes, geom, err = await _osrm_route_detail(origin_lat, origin_lng, dest_lat, dest_lng, osrm_url)
            if route_km is not None and minutes is not None:
                return {
                    "available": True,
                    "distance_type": "ROUTE_DISTANCE",
                    "eta_source": "OSRM_ROUTING",
                    "routing_provider": "OSRM",
                    "straight_line_km": straight_km,
                    "route_distance_km": route_km,
                    "eta_minutes": minutes,
                    "route_geometry": geom,
                    "calculated_at": now_iso,
                    "route_error": None,
                    "notice": "Road route distance and estimated travel time retrieved from OpenStreetMap OSRM (not traffic-guaranteed).",
                }
            if err:
                route_errors.append(err)
        except Exception as exc:  # noqa: BLE001
            route_errors.append(f"OSRM routing failed ({type(exc).__name__})")

    g_key = s.google_maps_api_key.strip()
    if g_key:
        try:
            async with httpx.AsyncClient(timeout=5) as c:
                r = await c.get(
                    "https://maps.googleapis.com/maps/api/distancematrix/json",
                    params={
                        "origins": f"{origin_lat},{origin_lng}",
                        "destinations": f"{dest_lat},{dest_lng}",
                        "departure_time": "now",
                        "key": g_key,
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
                    "routing_provider": "Google Maps Distance Matrix",
                    "straight_line_km": straight_km,
                    "route_distance_km": route_km,
                    "eta_minutes": minutes,
                    "route_geometry": None,
                    "calculated_at": now_iso,
                    "route_error": None,
                    "notice": "Road route distance and travel estimate retrieved from external routing provider.",
                }
        except Exception as exc:  # noqa: BLE001 - fall back to honest straight-line calculation
            route_errors.append(f"Google routing failed ({type(exc).__name__})")

    return {
        "available": True,
        "distance_type": "STRAIGHT_LINE_DISTANCE",
        "eta_source": "UNAVAILABLE",
        "routing_provider": "UNAVAILABLE",
        "straight_line_km": straight_km,
        "route_distance_km": None,
        "eta_minutes": None,
        "route_geometry": None,
        "calculated_at": now_iso,
        "route_error": "; ".join(route_errors) if route_errors else None,
        "notice": "Straight-line distance computed from coordinates. Live road routing API is unavailable or unconfigured, so road ETA is unavailable.",
    }
