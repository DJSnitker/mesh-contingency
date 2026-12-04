"""Where a position is, in words, from the map's named roads: "S 14th St &
Sayles Blvd", "CR 150, 0.6 mi N of FM 89", "0.4 mi W of US Hwy 83 & FM 707".

It uses only the map (basemap.py), so it works with no network. An
intersection is where two roads with different names cross, or where one
ends on another; "N Ave B" and "Ave B" are one road.
"""

import math

CELL = 0.01  # degrees: the grid the roads and intersections are filed in, about 1 km
ROAD_CELLS = 5  # how far to look for the nearest road: this many cells each way, about 5 km
CROSS_CELLS = 10  # and for its nearest intersection, about 10 km
ON_ROAD = 200  # metres: closer than this to a road is on it
AT_CROSSING = 150  # and closer than this to an intersection is at it
MEETS = 25  # metres: a road ending this close to another meets it (the map's lines are simplified)
DIRECTIONS = {"N", "S", "E", "W", "NE", "NW", "SE", "SW"}
METRES_PER_DEGREE = 111_320
FEET_PER_METRE = 3.28084
METRES_PER_MILE = 1609.344
COMPASS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def road_name(name):
    """A road's name as people write it: "I- 20" is "I-20"."""
    return " ".join(name.replace("- ", "-").split())


def same_road(name):
    """A road's name without the direction before or after it: "N Ave B" and
    "Ave B" are the same road, as are "E 4th St" and "W 4th St"."""
    words = name.split()
    while len(words) > 1 and words[0] in DIRECTIONS:
        words = words[1:]
    while len(words) > 1 and words[-1] in DIRECTIONS:
        words = words[:-1]
    return " ".join(words)


def _crossing(a, b, c, d):
    """Where segment a-b crosses segment c-d, or None."""
    rx, ry = b[0] - a[0], b[1] - a[1]
    sx, sy = d[0] - c[0], d[1] - c[1]
    cross = rx * sy - ry * sx
    if not cross:
        return None
    t = ((c[0] - a[0]) * sy - (c[1] - a[1]) * sx) / cross
    u = ((c[0] - a[0]) * ry - (c[1] - a[1]) * rx) / cross
    if 0 <= t <= 1 and 0 <= u <= 1:
        return a[0] + t * rx, a[1] + t * ry
    return None


def distance_text(metres):
    """0.4 mi, or 300 ft under a tenth of a mile."""
    miles = metres / METRES_PER_MILE
    if miles < 0.1:
        return f"{max(50, round(metres * FEET_PER_METRE / 50) * 50)} ft"
    return f"{miles:.1f} mi"


class StreetFinder:
    """The named roads of a map (basemap.build's dict), filed for finding
    the nearest to a point."""

    def __init__(self, data):
        self.k = math.cos(math.radians((data["bbox"][1] + data["bbox"][3]) / 2))
        self.segments = {}  # cell -> [(name, (lon, lat), (lon, lat))]
        names = data.get("names", [])
        named = [(road_name(road["name"]), line) for road in data.get("roads", []) for line in road["lines"]]
        ends = []
        named += [(road_name(names[i]), line) for i, line in zip(data.get("street_names", []),
                                                                 data.get("streets", []), strict=False) if i >= 0]
        for name, line in named:
            if not name:
                continue
            for a, b in zip(line, line[1:], strict=False):
                for cell in self._cells_of(a, b):
                    self.segments.setdefault(cell, []).append((name, tuple(a), tuple(b)))
            ends.append((name, tuple(line[0])))
            ends.append((name, tuple(line[-1])))
        found = {}  # (lon, lat) rounded -> ((lon, lat), {names})

        def add(point, *roads):
            key = (round(point[0], 4), round(point[1], 4))
            found.setdefault(key, (point, set()))[1].update(roads)

        for cell in self.segments.values():  # roads that cross
            for i, (name1, a, b) in enumerate(cell):
                for name2, c, d in cell[i + 1:]:
                    if same_road(name1) != same_road(name2) and (point := _crossing(a, b, c, d)):
                        add(point, name1, name2)
        for name, end in ends:  # and a road that ends on another
            for other, a, b in self._around(self.segments, end, 0):
                if same_road(other) != same_road(name):
                    metres, on = self._to_segment(end, a, b)
                    if metres <= MEETS:
                        add(on, name, other)
        self.crossings = {}  # cell -> [((lon, lat), names)], where two or more roads meet
        for point, roads in found.values():
            self.crossings.setdefault(self._cell(point), []).append((point, sorted(roads)))

    @staticmethod
    def _cell(point):
        return math.floor(point[0] / CELL), math.floor(point[1] / CELL)

    def _cells_of(self, a, b):
        (x1, y1), (x2, y2) = self._cell(a), self._cell(b)
        return [(x, y) for x in range(min(x1, x2), max(x1, x2) + 1) for y in range(min(y1, y2), max(y1, y2) + 1)]

    def _around(self, index, point, reach):
        x, y = self._cell(point)
        for dx in range(-reach, reach + 1):
            for dy in range(-reach, reach + 1):
                yield from index.get((x + dx, y + dy), ())

    def _xy(self, point, origin):
        """Metres east and north of origin."""
        return ((point[0] - origin[0]) * self.k * METRES_PER_DEGREE, (point[1] - origin[1]) * METRES_PER_DEGREE)

    def _to_segment(self, point, a, b):
        """(metres from point to the segment a-b, the nearest point on it)."""
        bx, by = self._xy(b, a)
        px, py = self._xy(point, a)
        length = bx * bx + by * by
        t = 0 if not length else max(0, min(1, (px * bx + py * by) / length))
        nearest = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        return math.hypot(*self._xy(point, nearest)), nearest

    def _compass(self, point, origin):
        x, y = self._xy(point, origin)
        return COMPASS[round(math.degrees(math.atan2(x, y)) / 45) % 8]

    def near(self, lat, lon):
        """Where (lat, lon) is, in words, or "" if no named road is within
        about 5 km."""
        point = (lon, lat)
        best = None
        for name, a, b in self._around(self.segments, point, ROAD_CELLS):
            metres, on = self._to_segment(point, a, b)
            if best is None or metres < best[0]:
                best = (metres, name, on)
        if best is None:
            return ""
        metres, road, on = best
        cross = None
        for spot, roads in self._around(self.crossings, on, CROSS_CELLS):
            others = [r for r in roads if same_road(r) != same_road(road)]
            if road in roads and others:
                metres_away = math.hypot(*self._xy(spot, on))
                if cross is None or metres_away < cross[0]:
                    cross = (metres_away, spot, others[0])
        if metres > ON_ROAD:  # off the road: say where from it
            if cross and cross[0] < 2 * METRES_PER_MILE:
                away = math.hypot(*self._xy(point, cross[1]))
                return f"{distance_text(away)} {self._compass(point, cross[1])} of {road} & {cross[2]}"
            return f"{distance_text(metres)} {self._compass(point, on)} of {road}"
        if cross is None:
            return road
        away = math.hypot(*self._xy(point, cross[1]))
        if away <= AT_CROSSING:
            return f"{road} & {cross[2]}"
        return f"{road}, {distance_text(away)} {self._compass(point, cross[1])} of {cross[2]}"
