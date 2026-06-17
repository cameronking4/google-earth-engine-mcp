# Geo-Measure MCP

A small, local Model Context Protocol (MCP) server that gives an AI assistant
(Claude Code in VS Code, GitHub Copilot, etc.) a set of **geospatial measurement
tools** backed entirely by **free, keyless open data**.

No Google Earth Engine licence, no API keys, no cloud account, no monthly fee,
nothing to keep running. The server starts on demand when the assistant calls it.

## Data sources

- **OpenStreetMap / Nominatim** - geocoding (place name to coordinates)
- **Open-Meteo Elevation API** - terrain elevation (Copernicus GLO-90 DEM, ~90 m)
- **pyproj + shapely** (on-device) - geodesic area, distance, perimeter on the WGS84 ellipsoid

## Tools

| Tool | What it does |
|------|--------------|
| `geocode` | Place name to latitude/longitude + bounding box |
| `measure_area` | Area (m2 / ha / km2) + perimeter of a polygon |
| `measure_distance` | Total length of a path, or polygon perimeter |
| `point_elevation` | Ground elevation at a single lat/lon |
| `elevation_profile` | Elevation profile + ascent/descent along a path |
| `terrain_stats` | Min/max/mean elevation + relief over a region |

### Geometry inputs

Every geometry-taking tool accepts any of:

- an inline **GeoJSON** string (Geometry, Feature, or FeatureCollection)
- a path to a **.geojson / .json** file
- a path to a **.kml** file (e.g. a boundary exported from Google Earth)

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe smoke_test.py   # optional proof-of-life
```

## Register with Claude Code (available in any VS Code project)

```powershell
claude mcp add geo-measure --scope user -- "<abs-path>\.venv\Scripts\python.exe" "<abs-path>\server.py"
```

Then in VS Code, ask your assistant things like:

- "Geocode Sishen mine and give me its bounding box."
- "What's the area of the polygon in `C:\sites\block-A.kml`?"
- "Elevation profile from -25.75,28.19 to -25.74,28.21."
- "Mean elevation and relief over this site boundary."

## Roadmap

- **Phase 2 (satellite):** vegetation index (NDVI), land-cover and
  change-over-time using free Sentinel-2 / Landsat imagery via Microsoft
  Planetary Computer (still free, still keyless). Adds higher-resolution
  terrain (Copernicus GLO-30) and KML/Shapefile region export.
