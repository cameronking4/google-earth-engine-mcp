"""Quick proof-of-life test for the geo-measure tools (offline maths + live data)."""
import json
import server as s

# ~1 km square near Pretoria: expect area ~0.99 km2, perimeter ~3.99 km
square = {
    "type": "Polygon",
    "coordinates": [[
        [28.190, -25.750], [28.200, -25.750],
        [28.200, -25.741], [28.190, -25.741], [28.190, -25.750],
    ]],
}
line = {
    "type": "LineString",
    "coordinates": [[28.190, -25.750], [28.200, -25.741], [28.210, -25.750]],
}
kml = """<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document><Placemark><Polygon>
<outerBoundaryIs><LinearRing><coordinates>
28.190,-25.750 28.200,-25.750 28.200,-25.741 28.190,-25.741 28.190,-25.750
</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></Document></kml>"""

print("=== OFFLINE ===")
print("[measure_area]      ", s.measure_area(json.dumps(square)).replace("\n", " | "))
print("[measure_distance]  ", s.measure_distance(json.dumps(line)).replace("\n", " | "))
print("[KML area]          ", s.measure_area(kml).replace("\n", " | "))

print("\n=== LIVE DATA (network) ===")
try:
    print("[geocode]           ", s.geocode("Pretoria, South Africa").split("\n")[0])
    print("[point_elevation]   ", s.point_elevation(-25.7479, 28.2293))
    print("[elevation_profile] ", s.elevation_profile(json.dumps(line), samples=20).replace("\n", " | "))
    print("[terrain_stats]     ", s.terrain_stats(json.dumps(square), grid=6).replace("\n", " | "))
except Exception as exc:
    print("  network test failed:", type(exc).__name__, exc)
