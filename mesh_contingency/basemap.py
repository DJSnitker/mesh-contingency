"""The console's map of the watched counties, for use with no network.

Built from the Census Bureau's TIGERweb (the county outlines, the towns, the
highways around them, and the streets and county roads in them) once there's
a network, and kept in basemap.json next to config.toml. It's built again
only when [alerts] counties changes, or a newer version of the bot draws more;
until the new one is ready the old one is shown.
Nothing of it is fetched while the map is being looked at.
"""

import asyncio
import concurrent.futures
import json
import os
import time
import urllib.parse
import urllib.request

from .streets import StreetFinder
from .weather import STATE_FIPS

BASEMAP_FILE = "basemap.json"
TIGER = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb"
COUNTIES = f"{TIGER}/tigerWMS_Current/MapServer/82/query"
PLACES = [f"{TIGER}/tigerWMS_Current/MapServer/{layer}/query" for layer in (28, 30)]  # incorporated, CDPs
ROADS = {f"{TIGER}/Transportation/MapServer/2/query": True,  # primary roads: interstates, US highways
         f"{TIGER}/Transportation/MapServer/4/query": False}  # secondary: state highways
STREETS = f"{TIGER}/Transportation/MapServer/8/query"  # local roads
# Of the local roads, the streets and county roads (S1400) and ramps (S1630), not private roads, alleys,
# parking lots or trails.
STREET_KINDS = ("S1400", "S1630")
VERSION = 3  # a map of an older version is built again
USER_AGENT = "mesh-contingency (map)"
TIMEOUT = 60
PLACES_DECIMALS = 4  # about 11 m
OUTLINE_SIMPLIFY = 0.002  # degrees, about 200 m: plenty for a county line
ROAD_SIMPLIFY = 0.0002  # about 20 m
STREET_SIMPLIFY = 0.0003
PAGE = 1000  # features per request; TIGERweb gives at most this many
WORKERS = 6  # requests at once, for the streets
RETRY_SECONDS = 600
PLACE_WORDS = (" city", " town", " village", " CDP", " borough")


def _get(url, params):
    request = urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        data = json.load(response)
    if "error" in data:
        raise ValueError(f"TIGERweb: {data['error'].get('message', 'error')}")
    return data


def _features(url, params):
    """Every feature a query finds, a page at a time, in order (several
    pages at once)."""
    count = _get(url, {**params, "returnCountOnly": "true", "f": "json"}).get("count", 0)
    params = {**params, "orderByFields": "OBJECTID", "resultRecordCount": PAGE}
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        pages = pool.map(lambda offset: _get(url, {**params, "resultOffset": offset}), range(0, count, PAGE))
        features = [feature for page in pages for feature in page.get("features", [])]
    if len(features) < count:
        raise ValueError(f"TIGERweb gave {len(features)} of {count} features")
    return features


def _round(line):
    return [[round(x, PLACES_DECIMALS), round(y, PLACES_DECIMALS)] for x, y in line]


def _lines(geometry):
    """A GeoJSON geometry's lines (or rings), as [[lon, lat], ...] each."""
    kind, coords = (geometry or {}).get("type"), (geometry or {}).get("coordinates") or []
    if kind in ("LineString",):
        return [coords]
    if kind in ("MultiLineString", "Polygon"):
        return coords
    if kind == "MultiPolygon":
        return [ring for polygon in coords for ring in polygon]
    return []


def _in_counties(outlines):
    """A test of whether a point (lon, lat) is in any of the counties."""
    boxes = []
    for outline in outlines:
        points = [p for ring in outline["rings"] for p in ring]
        boxes.append((min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points),
                      max(p[1] for p in points), outline["rings"]))
    return lambda lon, lat: any(w <= lon <= e and s <= lat <= n and _inside(lon, lat, rings)
                                for w, s, e, n, rings in boxes)


def _inside(lon, lat, rings):
    """True if the point is inside the rings (even-odd, so holes are out)."""
    inside = False
    for ring in rings:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1], strict=True):
            if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
                inside = not inside
    return inside


def _town_name(name):
    for word in PLACE_WORDS:
        if name.endswith(word):
            return name[: -len(word)]
    return name


def build(counties):
    """The map of these counties ("Taylor, TX", ...): {"counties", "built",
    "bbox": [west, south, east, north], "outlines": [{"name", "rings"}],
    "towns": [{"name", "lat", "lon", "area"}], "roads": [{"name",
    "primary", "lines"}], "streets": [line], "street_names": [index in
    names, or -1], "names": [name], "version"}, every point [lon, lat], every
    line [[lon, lat], ...]; the streets are the ones that start in the
    counties. Blocks; raises on a
    network or TIGERweb problem, or a county it doesn't know."""
    by_state = {}
    for county in counties:
        name, state = county.rsplit(", ", 1)
        by_state.setdefault(STATE_FIPS[state.upper()], []).append(name)
    outlines, found = [], set()
    for fips, names in by_state.items():
        quoted = ",".join("'" + name.replace("'", "''") + "'" for name in names)
        data = _get(COUNTIES, {"where": f"STATE='{fips}' AND BASENAME IN ({quoted})", "outFields": "BASENAME",
                               "returnGeometry": "true", "maxAllowableOffset": OUTLINE_SIMPLIFY, "outSR": 4326,
                               "f": "geojson"})
        for feature in data.get("features", []):
            name = feature["properties"]["BASENAME"]
            found.add((fips, name.lower()))
            outlines.append({"name": name, "rings": [_round(ring) for ring in _lines(feature["geometry"])]})
    missing = [c for c in counties if (STATE_FIPS[c.rsplit(", ", 1)[1].upper()], c.rsplit(", ", 1)[0].lower())
               not in found]
    if missing:
        raise ValueError(f"TIGERweb has no county {', '.join(missing)}")
    points = [p for outline in outlines for ring in outline["rings"] for p in ring]
    bbox = [min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points),
            max(p[1] for p in points)]
    envelope = {"geometry": ",".join(map(str, bbox)), "geometryType": "esriGeometryEnvelope", "inSR": 4326,
                "spatialRel": "esriSpatialRelIntersects", "outSR": 4326}
    in_counties = _in_counties(outlines)
    towns = []
    for url in PLACES:
        for feature in _features(url, {**envelope, "where": "1=1", "outFields": "NAME,INTPTLAT,INTPTLON,AREALAND",
                                        "returnGeometry": "false", "f": "json"}):
            row = feature["attributes"]
            lat, lon = float(row["INTPTLAT"]), float(row["INTPTLON"])
            if in_counties(lon, lat):
                towns.append({"name": _town_name(row["NAME"]), "lat": round(lat, PLACES_DECIMALS),
                              "lon": round(lon, PLACES_DECIMALS), "area": int(row.get("AREALAND") or 0)})
    towns.sort(key=lambda town: -town["area"])
    roads = []
    for url, primary in ROADS.items():
        for feature in _features(url, {**envelope, "where": "1=1", "outFields": "NAME", "returnGeometry": "true",
                                       "maxAllowableOffset": ROAD_SIMPLIFY, "f": "geojson"}):
            lines = [_round(line) for line in _lines(feature.get("geometry")) if len(line) > 1]
            if lines:
                roads.append({"name": (feature.get("properties") or {}).get("NAME") or "", "primary": primary,
                              "lines": lines})
    kinds = ",".join(f"'{kind}'" for kind in STREET_KINDS)
    streets, street_names, names = [], [], {}
    for feature in _features(STREETS, {**envelope, "where": f"MTFCC IN ({kinds})", "outFields": "NAME",
                                       "returnGeometry": "true", "maxAllowableOffset": STREET_SIMPLIFY,
                                       "f": "geojson"}):
        name = (feature.get("properties") or {}).get("NAME") or ""
        for line in _lines(feature.get("geometry")):
            if len(line) > 1 and in_counties(*line[0]):
                streets.append(_round(line))
                street_names.append(names.setdefault(name, len(names)) if name else -1)
    return {"version": VERSION, "counties": list(counties), "built": time.time(), "bbox": bbox, "outlines": outlines,
            "towns": towns, "roads": roads, "streets": streets, "street_names": street_names, "names": list(names)}


class Basemap:
    """The map, from basemap.json in data_dir (or only in memory if None),
    built in the background when it's missing or for other counties."""

    def __init__(self, data_dir, counties, builder=build):
        self.path = data_dir / BASEMAP_FILE if data_dir is not None else None
        self.counties = list(counties)
        self.builder = builder
        self.problem = None  # why the last build failed, until one works
        self.building = False
        self.body = None  # the map as JSON bytes, for the console
        self.data = None
        self.finder = None  # a StreetFinder for the map, once it's ready
        if self.path is not None:
            try:
                self.body = self.path.read_bytes()
                self.data = json.loads(self.body)
            except (OSError, ValueError):
                self.body = self.data = None

    @property
    def current(self):
        return (self.data is not None and self.data.get("version") == VERSION
                and sorted(self.data.get("counties", [])) == sorted(self.counties))

    def status(self):
        """For the console: {"ready", "built", "building", "problem", "counties"}."""
        return {"ready": self.data is not None, "built": (self.data or {}).get("built"),
                "building": self.building, "problem": self.problem, "counties": len(self.counties)}

    def near(self, lat, lon):
        """Where a position is, in words, from the map's roads ("" if none
        is near), or None until the map is ready."""
        return self.finder.near(lat, lon) if self.finder is not None else None

    async def _find_streets(self):
        try:
            self.finder = await asyncio.to_thread(StreetFinder, self.data)
        except Exception as e:  # a damaged map: it's built again when it's out of date
            print(f"Map: couldn't read its streets ({e or type(e).__name__})", flush=True)

    async def run(self):
        """Build the map if it isn't current, trying again every
        RETRY_SECONDS until it works."""
        if self.data is not None:
            await self._find_streets()
        while self.counties and not self.current:
            self.building = True
            try:
                data = await asyncio.to_thread(self.builder, self.counties)
            except Exception as e:  # no network, TIGERweb down, a county it doesn't know
                if self.problem is None:
                    print(f"Map: couldn't build it ({e or type(e).__name__}); trying again every "
                          f"{RETRY_SECONDS // 60} min", flush=True)
                self.problem = str(e) or type(e).__name__
                self.building = False
                await asyncio.sleep(RETRY_SECONDS)
                continue
            self.building = False
            self.problem = None
            self._keep(data)
            await self._find_streets()
            print(f"Map: built for {len(self.counties)} counties ({len(data['towns'])} towns, "
                  f"{len(data['roads'])} highways, {len(data.get('streets', []))} streets)", flush=True)

    def _keep(self, data):
        self.body = json.dumps(data, separators=(",", ":")).encode()
        self.data = data
        if self.path is None:
            return
        temp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with open(fd, "wb") as f:
            f.write(self.body)
        os.replace(temp, self.path)
