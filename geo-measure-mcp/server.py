"""
Geo-Measure MCP server.

Free, keyless geospatial measurement tools backed entirely by open data:

  - OpenStreetMap / Nominatim   -> geocoding (place name -> coordinates + bbox)
  - Open-Meteo Elevation API    -> terrain elevation (Copernicus GLO-90 DEM, ~90 m)
  - pyproj + shapely (on-device) -> geodesic area / distance / perimeter

No API keys. No cloud account. No Earth Engine licence. Nothing to keep running.

Geometry inputs accept any of:
  - an inline GeoJSON string (Geometry, Feature, or FeatureCollection)
  - a path to a .geojson / .json file
  - a path to a .kml file (e.g. exported from Google Earth)

Built for Faolan project-controls measurements driven from VS Code via MCP.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any
from xml.etree import ElementTree as ET

import httpx

# Keep stdio clean: httpx/httpcore INFO chatter goes nowhere useful for an MCP server.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
from pyproj import Geod
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("geo-measure")

GEOD = Geod(ellps="WGS84")
USER_AGENT = "FaolanGeoMeasure/1.0 (Faolan Consulting; project controls measurement)"
ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
HTTP_TIMEOUT = 30.0


# --------------------------------------------------------------------------- #
# Geometry loading                                                            #
# --------------------------------------------------------------------------- #

def _local(tag: str) -> str:
    """Strip an XML namespace, returning the local tag name."""
    return tag.rsplit("}", 1)[-1]


def _kml_coords(text: str) -> list[list[float]]:
    """Parse a KML <coordinates> blob into a list of [lon, lat] pairs."""
    pairs: list[list[float]] = []
    for token in text.replace("\n", " ").split():
        parts = token.split(",")
        if len(parts) >= 2:
            pairs.append([float(parts[0]), float(parts[1])])
    return pairs


def _kml_to_geojson(text: str) -> dict:
    """Extract the first Polygon, LineString, or Point geometry from a KML string."""
    root = ET.fromstring(text)
    polygons: list[Any] = []
    lines: list[Any] = []
    points: list[Any] = []

    for el in root.iter():
        tag = _local(el.tag)
        if tag == "Polygon":
            outer = None
            for sub in el.iter():
                if _local(sub.tag) == "outerBoundaryIs":
                    for c in sub.iter():
                        if _local(c.tag) == "coordinates" and c.text:
                            outer = _kml_coords(c.text)
                            break
                if outer:
                    break
            if outer:
                polygons.append(outer)
        elif tag == "LineString":
            for c in el.iter():
                if _local(c.tag) == "coordinates" and c.text:
                    lines.append(_kml_coords(c.text))
                    break
        elif tag == "Point":
            for c in el.iter():
                if _local(c.tag) == "coordinates" and c.text:
                    points.append(_kml_coords(c.text))
                    break

    if polygons:
        return {"type": "Polygon", "coordinates": [polygons[0]]}
    if lines:
        return {"type": "LineString", "coordinates": lines[0]}
    if points and points[0]:
        return {"type": "Point", "coordinates": points[0][0]}
    raise ValueError("No Polygon, LineString, or Point geometry found in the KML.")


def _geojson_to_geometry(obj: dict) -> dict:
    """Reduce a GeoJSON Feature / FeatureCollection / Geometry to a bare geometry dict."""
    t = obj.get("type")
    if t == "FeatureCollection":
        feats = obj.get("features") or []
        if not feats:
            raise ValueError("FeatureCollection contains no features.")
        return feats[0]["geometry"]
    if t == "Feature":
        return obj["geometry"]
    if t:
        return obj
    raise ValueError("Unrecognised GeoJSON object.")


def load_geometry(source: str) -> BaseGeometry:
    """
    Resolve a geometry from an inline GeoJSON string or a file path
    (.geojson/.json/.kml) into a shapely geometry.
    """
    source = source.strip()

    if os.path.exists(source):
        with open(source, "r", encoding="utf-8") as fh:
            raw = fh.read()
        if source.lower().endswith(".kml"):
            geom = _kml_to_geojson(raw)
        else:
            geom = _geojson_to_geometry(json.loads(raw))
    elif source.startswith("<"):
        geom = _kml_to_geojson(source)
    else:
        geom = _geojson_to_geometry(json.loads(source))

    return shape(geom)


# --------------------------------------------------------------------------- #
# Elevation helpers                                                           #
# --------------------------------------------------------------------------- #

def _fetch_elevations(coords: list[tuple[float, float]]) -> list[float]:
    """Return elevations (m) for a list of (lat, lon) pairs, batching at 100/req."""
    out: list[float] = []
    with httpx.Client(timeout=HTTP_TIMEOUT, headers={"User-Agent": USER_AGENT}) as client:
        for i in range(0, len(coords), 100):
            batch = coords[i:i + 100]
            lats = ",".join(f"{lat:.6f}" for lat, _ in batch)
            lons = ",".join(f"{lon:.6f}" for _, lon in batch)
            resp = client.get(ELEVATION_URL, params={"latitude": lats, "longitude": lons})
            resp.raise_for_status()
            out.extend(resp.json()["elevation"])
    return out


def _densify_line(coords: list[list[float]], samples: int) -> list[tuple[float, float]]:
    """
    Sample `samples` points evenly (by geodesic distance) along a polyline.
    coords is a list of [lon, lat]; returns (lat, lon) sample points.
    """
    if len(coords) < 2:
        return [(coords[0][1], coords[0][0])] if coords else []

    # cumulative geodesic distance at each vertex
    cum = [0.0]
    for (lon1, lat1), (lon2, lat2) in zip(coords, coords[1:]):
        _, _, d = GEOD.inv(lon1, lat1, lon2, lat2)
        cum.append(cum[-1] + d)
    total = cum[-1]

    pts: list[tuple[float, float]] = []
    for s in range(samples):
        target = total * s / (samples - 1)
        # find segment containing target distance
        seg = 0
        while seg < len(cum) - 2 and cum[seg + 1] < target:
            seg += 1
        lon1, lat1 = coords[seg]
        lon2, lat2 = coords[seg + 1]
        seg_len = cum[seg + 1] - cum[seg]
        if seg_len <= 0:
            pts.append((lat1, lon1))
            continue
        frac = (target - cum[seg]) / seg_len
        az, _, _ = GEOD.inv(lon1, lat1, lon2, lat2)
        lon, lat, _ = GEOD.fwd(lon1, lat1, az, seg_len * frac)
        pts.append((lat, lon))
    return pts


def _line_coords(geom: BaseGeometry) -> list[list[float]]:
    """Extract an ordered [lon, lat] vertex list from a line or polygon boundary."""
    if geom.geom_type == "LineString":
        return [list(c) for c in geom.coords]
    if geom.geom_type in ("Polygon",):
        return [list(c) for c in geom.exterior.coords]
    if geom.geom_type == "Point":
        return [[geom.x, geom.y]]
    raise ValueError(f"Cannot extract a path from geometry type '{geom.geom_type}'.")


# --------------------------------------------------------------------------- #
# Tools                                                                       #
# --------------------------------------------------------------------------- #

@mcp.tool()
def geocode(query: str) -> str:
    """
    Look up a place name and return its coordinates and bounding box.

    Use this to turn a location like "Sishen mine, South Africa" or a street
    address into latitude/longitude so other measurement tools can act on it.
    Returns the best match with lat, lon, and a bbox [south, north, west, east].
    """
    with httpx.Client(timeout=HTTP_TIMEOUT, headers={"User-Agent": USER_AGENT}) as client:
        resp = client.get(
            NOMINATIM_URL,
            params={"q": query, "format": "json", "limit": 1, "polygon_geojson": 0},
        )
        resp.raise_for_status()
        results = resp.json()

    if not results:
        return f"No location found for '{query}'."

    r = results[0]
    lat, lon = float(r["lat"]), float(r["lon"])
    bb = [float(x) for x in r["boundingbox"]]  # [south, north, west, east]
    return (
        f"Match: {r.get('display_name', query)}\n"
        f"Latitude: {lat:.6f}\nLongitude: {lon:.6f}\n"
        f"Bounding box [S, N, W, E]: {bb[0]:.6f}, {bb[1]:.6f}, {bb[2]:.6f}, {bb[3]:.6f}\n"
        f"GeoJSON point: {json.dumps({'type': 'Point', 'coordinates': [lon, lat]})}"
    )


@mcp.tool()
def measure_area(geometry: str) -> str:
    """
    Measure the area and perimeter of a polygon on the WGS84 ellipsoid (geodesic,
    accurate at any size/latitude).

    `geometry` may be an inline GeoJSON Polygon/Feature/FeatureCollection string,
    or a path to a .geojson/.json/.kml file (e.g. a Google Earth site boundary).
    Returns area in m2, hectares, and km2, plus perimeter in m and km.
    """
    geom = load_geometry(geometry)
    if geom.geom_type not in ("Polygon", "MultiPolygon"):
        return f"Expected a polygon, got '{geom.geom_type}'. Use measure_distance for lines."

    area_m2, perim_m = GEOD.geometry_area_perimeter(geom)
    area_m2 = abs(area_m2)
    return (
        f"Area: {area_m2:,.1f} m2  ({area_m2 / 10_000:,.4f} ha  |  {area_m2 / 1_000_000:,.6f} km2)\n"
        f"Perimeter: {perim_m:,.1f} m  ({perim_m / 1000:,.4f} km)"
    )


@mcp.tool()
def measure_distance(geometry: str) -> str:
    """
    Measure the total geodesic length of a path (LineString) or the perimeter of
    a polygon, on the WGS84 ellipsoid.

    `geometry` may be an inline GeoJSON LineString/Polygon string, or a path to a
    .geojson/.json/.kml file. Returns total length in m and km, and segment count.
    """
    geom = load_geometry(geometry)
    coords = _line_coords(geom)
    if len(coords) < 2:
        return "Need at least two points to measure a distance."

    total = 0.0
    for (lon1, lat1), (lon2, lat2) in zip(coords, coords[1:]):
        _, _, d = GEOD.inv(lon1, lat1, lon2, lat2)
        total += d
    return (
        f"Total length: {total:,.1f} m  ({total / 1000:,.4f} km)\n"
        f"Segments: {len(coords) - 1}  (vertices: {len(coords)})"
    )


@mcp.tool()
def point_elevation(latitude: float, longitude: float) -> str:
    """
    Get the ground elevation at a single point (Copernicus GLO-90 DEM, ~90 m).
    Returns metres above sea level.
    """
    elev = _fetch_elevations([(latitude, longitude)])[0]
    return f"Elevation at ({latitude:.6f}, {longitude:.6f}): {elev:,.1f} m"


@mcp.tool()
def elevation_profile(geometry: str, samples: int = 50) -> str:
    """
    Sample an elevation profile along a path and report terrain statistics.

    `geometry` is an inline GeoJSON LineString string (or a .geojson/.kml file path).
    `samples` is the number of evenly spaced points (2-200, default 50).
    Returns min/max/mean elevation, total ascent/descent, and start/end elevation,
    using the Copernicus GLO-90 DEM (~90 m).
    """
    samples = max(2, min(int(samples), 200))
    geom = load_geometry(geometry)
    coords = _line_coords(geom)
    if len(coords) < 2:
        return "Need at least two points for an elevation profile."

    pts = _densify_line(coords, samples)
    elevs = _fetch_elevations(pts)

    ascent = sum(max(0.0, b - a) for a, b in zip(elevs, elevs[1:]))
    descent = sum(max(0.0, a - b) for a, b in zip(elevs, elevs[1:]))
    # total path length for context
    total_len = 0.0
    for (lon1, lat1), (lon2, lat2) in zip(coords, coords[1:]):
        _, _, d = GEOD.inv(lon1, lat1, lon2, lat2)
        total_len += d

    return (
        f"Elevation profile over {total_len / 1000:,.3f} km ({samples} samples):\n"
        f"  Min: {min(elevs):,.1f} m   Max: {max(elevs):,.1f} m   "
        f"Mean: {sum(elevs) / len(elevs):,.1f} m   Range: {max(elevs) - min(elevs):,.1f} m\n"
        f"  Start: {elevs[0]:,.1f} m   End: {elevs[-1]:,.1f} m   "
        f"Net: {elevs[-1] - elevs[0]:+,.1f} m\n"
        f"  Total ascent: {ascent:,.1f} m   Total descent: {descent:,.1f} m"
    )


@mcp.tool()
def terrain_stats(geometry: str, grid: int = 12) -> str:
    """
    Estimate terrain statistics over a region by sampling a grid of elevation
    points inside its bounding box.

    `geometry` is an inline GeoJSON Polygon string (or a .geojson/.kml file path).
    `grid` is the sampling resolution per axis (4-25, default 12 -> up to 144 points).
    Returns min/max/mean elevation and relief (max-min) for the region. Approximate;
    resolution is the ~90 m Copernicus GLO-90 DEM.
    """
    grid = max(4, min(int(grid), 25))
    geom = load_geometry(geometry)
    minx, miny, maxx, maxy = geom.bounds  # lon/lat

    pts: list[tuple[float, float]] = []
    for i in range(grid):
        for j in range(grid):
            lon = minx + (maxx - minx) * (i + 0.5) / grid
            lat = miny + (maxy - miny) * (j + 0.5) / grid
            pts.append((lat, lon))

    elevs = _fetch_elevations(pts)
    return (
        f"Terrain over bbox [S {miny:.5f}, N {maxy:.5f}, W {minx:.5f}, E {maxx:.5f}] "
        f"({len(pts)} samples):\n"
        f"  Min: {min(elevs):,.1f} m   Max: {max(elevs):,.1f} m   "
        f"Mean: {sum(elevs) / len(elevs):,.1f} m   Relief: {max(elevs) - min(elevs):,.1f} m"
    )


if __name__ == "__main__":
    mcp.run()
