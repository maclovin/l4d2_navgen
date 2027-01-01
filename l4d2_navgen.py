#!/usr/bin/env python3
"""Generate the navigation mesh (.nav) of a Left 4 Dead 2 map.

    python l4d2_navgen.py mymap.vmf                 writes mymap.nav to the game's maps folder
    python l4d2_navgen.py mymap.bsp                 writes mymap.nav next to the .bsp
    python l4d2_navgen.py mymap.vmf -o out/my.nav   writes to the given file
    python l4d2_navgen.py mymap                     looks for mymap.vmf in sdk_content/mapsrc,
                                                    then for mymap.bsp in the game's maps folder
    python l4d2_navgen.py mymap --regenerate        ignores the existing .nav, starts over

The game can only open compiled maps. A .bsp is used as it is. For a .vmf, the .bsp in
the game's maps folder is used if it is newer; otherwise the script compiles a temporary
copy.

Folders, compilers and game options of this machine are in l4d2_navgen.ini, next to
this file. Without it, or without one of its keys, a Steam install is assumed.

It reads the compiled map to find the start, items, ladders, saferooms and finale,
opens the game on a temporary copy, runs Valve's own generator from those points,
looks around the navmesh for any surface still without it (the top of a vehicle, a
crate, any model) and generates there too, registers ladders, deletes areas far from
the playable space, marks the special areas and reports anything survivors cannot reach.

When the .nav already exists, it is loaded and only what is missing is added.

Standard library only. Requires Windows, with Steam running and the game closed.
The scripts that run inside the game (Squirrel) are in the vscripts folder next to
this file.
"""
from __future__ import annotations

import argparse
import configparser
import itertools
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

Vec2 = Tuple[float, float]
Vec3 = Tuple[float, float, float]
Plane = Tuple[float, float, float, float]  # normal x, y, z and distance d: n . p = d
Cell = Tuple[int, int]                     # a square of a grid on the ground
AreaKey = Tuple[int, ...]
Entity = Dict[str, str]

TEMP = "navgen_tmp"  # every temporary file starts with this
ERROR_LOG = Path("navgen_error.log")  # in the current folder, when something fails
SCRIPTS = Path(__file__).resolve().parent / "vscripts"
# Optional; next to the .exe when frozen.
CONFIG = (Path(sys.executable).parent if getattr(sys, "frozen", False)
          else Path(__file__).resolve().parent) / "l4d2_navgen.ini"

# Spawn attributes of nav areas.
START, CHECKPOINT, FINALE = 128, 2048, 64

# Heights from the Valve Developer Community (Dimensions/Left 4 Dead, Level Standards).
STEP_HEIGHT = 18          # anyone walks over this
JUMP_HEIGHT = 56          # survivors jump this high
CLIMB_HEIGHT = 180        # common infected and the Tank climb this high, where the
                          # navmesh links the two areas
JUMP_GAP = 50             # widest horizontal distance linked by a jump or climb

SAFEROOM_RADIUS = 500     # a start this close to a saferoom door may be in a saferoom
SAFEROOM_LIMIT = 500000   # square units (about 320 m2); a larger room is not a saferoom
CABIN_LIMIT = 400       # wider func_elevators are moving scenery, such as bridges
WALKABLE = "nav_walkable"  # name of the info_target that asks for navmesh on an object
CELL = 250.0              # grid used to measure the margin around the playable space

# Surface scan: grid spacing, how far around an area and how far above it to look.
SCAN_STEP, SCAN_REACH, SCAN_HIGH = 32, 96, 400
ROOM = 56                 # free height a crouching survivor needs
SURFACE_WIDTH = 60        # narrowest surface the generator makes an area on
NEW_AREA_TOLERANCE = 30   # adding to a navmesh, no area is made this close to another

OFFICIAL = re.compile(
    r"^(c\d+m\d+_.*|credits|curling_stadium|tutorial_standards(_vs)?)$", re.I)
# Places somebody has to be able to reach.
TARGETS = re.compile(r"^(weapon_|upgrade_|info_zombie_spawn$|info_survivor_rescue$|"
                     r"trigger_finale$|prop_door_rotating_checkpoint$)")


class NavError(Exception):
    pass


# --------------------------------------------------------------------------
# Geometry
# --------------------------------------------------------------------------
def vec3(values: Iterable[float]) -> Vec3:
    x, y, z = values
    return (x, y, z)


def parse_vector(text: str) -> Vec3:
    """The vector in an entity value such as "1 2 3", or the origin."""
    try:
        return vec3(float(x) for x in text.split()[:3])
    except ValueError:
        return (0.0, 0.0, 0.0)


def distance(a: Sequence[float], b: Sequence[float]) -> float:
    return float(sum((x - y) ** 2 for x, y in zip(a, b)) ** .5)


def dot(u: Sequence[float], v: Sequence[float]) -> float:
    return u[0]*v[0] + u[1]*v[1] + u[2]*v[2]


def cross(u: Sequence[float], v: Sequence[float]) -> Vec3:
    return (u[1]*v[2] - u[2]*v[1], u[2]*v[0] - u[0]*v[2], u[0]*v[1] - u[1]*v[0])


class Box(NamedTuple):
    mins: Vec3
    maxs: Vec3

    @property
    def center(self) -> Vec3:
        return vec3((a + b) / 2 for a, b in zip(self.mins, self.maxs))


# --------------------------------------------------------------------------
# What the map needs from its navmesh
# --------------------------------------------------------------------------
class Target(NamedTuple):
    """A place somebody has to be able to reach."""
    classname: str
    pos: Vec3


class LadderFace(NamedTuple):
    center: Vec3
    normal: Vec2  # horizontal, pointing out of the brush


class Ladder(NamedTuple):
    box: Box
    faces: List[LadderFace]  # the widest first


@dataclass
class Elevator:
    model: str           # "*N", the brush model of the cabin
    origin: Vec3
    box: Box             # where the cabin is in the compiled map
    stops: List[float]   # heights of the stops, relative to where the cabin is

    def cabin_points(self) -> List[Vec3]:
        """A point just above the bottom of the cabin, at each stop."""
        x, y, _ = self.box.center
        return [(x, y, self.box.mins[2] + stop + 48) for stop in self.stops]

    def landing_points(self) -> List[Vec3]:
        """Points in the cabin and just outside each of its sides, at each stop."""
        mins, maxs = self.box
        x, y = (maxs[0] - mins[0]) / 2 + 40, (maxs[1] - mins[1]) / 2 + 40
        return [(cx + dx, cy + dy, z) for cx, cy, z in self.cabin_points()
                for dx, dy in ((0, 0), (x, 0), (-x, 0), (0, y), (0, -y))]


@dataclass
class MapInfo:
    starts: List[Vec3] = field(default_factory=list)
    start_known: bool = True  # False when the starts are a guess
    targets: List[Target] = field(default_factory=list)
    finales: List[Vec3] = field(default_factory=list)
    exits: List[Box] = field(default_factory=list)     # info_changelevel volumes
    doors: List[Vec3] = field(default_factory=list)    # saferoom doors
    ladders: List[Ladder] = field(default_factory=list)
    elevators: List[Elevator] = field(default_factory=list)
    walkables: List[Vec3] = field(default_factory=list)  # objects marked nav_walkable
    warnings: List[str] = field(default_factory=list)

    def required_points(self) -> List[Vec3]:
        """Places that must get an area: every target and start."""
        return [target.pos for target in self.targets] + self.starts


# --------------------------------------------------------------------------
# Reading the .bsp
# --------------------------------------------------------------------------
LUMP_ENTITIES, LUMP_PLANES, LUMP_NODES, LUMP_LEAVES = 0, 1, 5, 10
LUMP_MODELS, LUMP_LEAF_BRUSHES, LUMP_BRUSHES, LUMP_BRUSH_SIDES = 14, 17, 18, 19
# Layout of the records of each lump; "x" are bytes this script does not need.
PLANE = "<4fi"         # normal, distance, type
NODE = "<3i20x"        # plane, front child, back child
LEAF = "<20x4H4x"      # first leaf face, leaf faces, first leaf brush, leaf brushes
MODEL = "<9f3i"        # mins, maxs, origin, head node, first face, faces
LEAF_BRUSH = "<H"      # brush
BRUSH = "<3i"          # first side, sides, contents
BRUSH_SIDE = "<HhhH"   # plane, texture info, displacement, bevel
CONTENTS_LADDER = 0x20000000


class Bsp:
    """The parts of a compiled map this script needs."""

    def __init__(self, path: Path) -> None:
        self.data = path.read_bytes()
        if self.data[:4] != b"VBSP":
            raise NavError(f"{path} is not a valid .bsp file")
        lumps = [struct.unpack_from("<3I", self.data, 8 + i * 16) for i in range(64)]
        # L4D2 stores (version, offset, length); other games (offset, length, version).
        if lumps[0][0] < 1036:
            self.lumps = [(offset, length) for _, offset, length in lumps]
        else:
            self.lumps = [(offset, length) for offset, length, _ in lumps]
        self.entities = self._read_entities()
        self.models = self._records(LUMP_MODELS, MODEL)

    def _lump(self, n: int) -> bytes:
        offset, length = self.lumps[n]
        return self.data[offset:offset + length]

    def _records(self, n: int, fmt: str) -> List[Tuple[Any, ...]]:
        raw = self._lump(n)
        size = struct.calcsize(fmt)
        return list(struct.iter_unpack(fmt, raw[:len(raw) // size * size]))

    def _read_entities(self) -> List[Entity]:
        text = self._lump(LUMP_ENTITIES).decode("latin1")
        return [dict(re.findall(r'"([^"]*)"\s+"([^"]*)"', block))
                for block in re.findall(r"\{(.*?)\n\}", text, re.S)]

    def bounds(self, entity: Entity) -> Optional[Box]:
        """World bounds of a brush entity, or None."""
        m = re.match(r"\*(\d+)$", entity.get("model", ""))
        if not m or int(m[1]) >= len(self.models):
            return None
        model = self.models[int(m[1])]
        origin = parse_vector(entity.get("origin", "0 0 0"))
        return Box(vec3(model[i] + origin[i] for i in range(3)),
                   vec3(model[i + 3] + origin[i] for i in range(3)))

    def _world_brushes(self) -> Set[int]:
        """Brushes in the leaves of the world (model 0)."""
        nodes = self._records(LUMP_NODES, NODE)
        leaves = self._records(LUMP_LEAVES, LEAF)
        leaf_brushes = [r[0] for r in self._records(LUMP_LEAF_BRUSHES, LEAF_BRUSH)]
        found: Set[int] = set()
        stack = [self.models[0][9]]  # head node
        while stack:
            n = stack.pop()
            if n >= 0:
                stack.extend(nodes[n][1:3])
            else:  # a leaf, numbered -1 - n
                _, _, first, count = leaves[-1 - n]
                found.update(leaf_brushes[first:first + count])
        return found

    def ladders(self) -> List[Ladder]:
        """Ladders made of world brushes textured with toolsinvisibleladder.

        func_simpleladder entities are left out: the game registers those itself.
        """
        brushes = self._records(LUMP_BRUSHES, BRUSH)
        sides = self._records(LUMP_BRUSH_SIDES, BRUSH_SIDE)
        planes = self._records(LUMP_PLANES, PLANE)
        result = []
        for i in sorted(self._world_brushes()):
            first, count, contents = brushes[i]
            if not contents & CONTENTS_LADDER:
                continue
            brush_planes: List[Plane] = [planes[side[0]][:4]
                                         for side in sides[first:first + count]]
            points = brush_vertices(brush_planes)
            if len(points) < 4:
                continue
            box = Box(vec3(min(p[k] for p in points) for k in range(3)),
                      vec3(max(p[k] for p in points) for k in range(3)))
            if box.maxs[2] - box.mins[2] < 32:
                continue
            faces = []
            for plane in brush_planes:
                if abs(plane[2]) > 0.1:
                    continue  # not upright
                face = [p for p in points if abs(dot(p, plane) - plane[3]) < 0.1]
                if len(face) < 3:
                    continue
                middle = vec3((min(p[k] for p in face) + max(p[k] for p in face)) / 2
                              for k in range(3))
                width = max(distance(a[:2], b[:2]) for a in face for b in face)
                faces.append((width, LadderFace(middle, (plane[0], plane[1]))))
            # The climbable face is a wide one; the game discards those facing a wall.
            faces.sort(key=lambda f: -f[0])
            result.append(Ladder(box, [face for _, face in faces[:4]]))
        return result


def brush_vertices(planes: Sequence[Plane]) -> List[Vec3]:
    """Vertices of the convex solid bounded by the planes (n . p <= d)."""
    found: Dict[Vec3, Vec3] = {}
    for a, b, c in itertools.combinations(planes, 3):
        # Where the three planes meet, by Cramer's rule.
        bc, ca, ab = cross(b, c), cross(c, a), cross(a, b)
        det = dot(a, bc)
        if abs(det) < 1e-6:
            continue  # they do not meet in a single point
        p = vec3((a[3]*bc[k] + b[3]*ca[k] + c[3]*ab[k]) / det for k in range(3))
        if all(dot(n, p) <= n[3] + 0.05 for n in planes):
            found[vec3(round(x, 1) for x in p)] = p
    return list(found.values())


# --------------------------------------------------------------------------
# Rules: what the map needs from its navmesh
# --------------------------------------------------------------------------
def analyze(bsp: Bsp) -> MapInfo:
    """Finds what the navmesh has to cover and mark."""
    info = MapInfo(ladders=bsp.ladders(), elevators=find_elevators(bsp))
    seen: Set[Tuple[int, int, int]] = set()
    survivors: List[Vec3] = []
    landmarks: List[Vec3] = []
    for entity in bsp.entities:
        cls = entity.get("classname", "")
        box = bsp.bounds(entity)
        if box is not None:
            pos = box.center
        elif "origin" in entity:
            pos = parse_vector(entity["origin"])
        else:
            continue
        if entity.get("targetname", "").lower().startswith(WALKABLE):
            info.walkables.append(pos)
            info.targets.append(Target(WALKABLE, pos))
        elif cls == "info_player_start":
            info.starts.append(pos)
        elif cls == "info_survivor_position":
            survivors.append(pos)
        elif cls == "info_landmark":
            landmarks.append(pos)
        elif cls == "info_changelevel" and box is not None:
            info.exits.append(box)
            info.targets.append(Target(cls, pos))
        elif TARGETS.match(cls):
            if cls == "trigger_finale":
                info.finales.append(pos)
            if cls == "prop_door_rotating_checkpoint":
                info.doors.append(pos)
            # Items close together count once.
            cell = (int(pos[0] // 96), int(pos[1] // 96), int(pos[2] // 96))
            if cell not in seen:
                seen.add(cell)
                info.targets.append(Target(cls, pos))

    if info.starts:
        # Survivor positions far from the start belong to cutscenes, not to the spawn.
        info.starts += [p for p in survivors if distance(p, info.starts[0]) < 512]
    else:
        # Mid-campaign maps start in a saferoom, at the info_landmark away from the exit.
        entrances = [m for m in landmarks
                     if any(distance(m, door) < 700 for door in info.doors)
                     and all(distance(m, way_out.center) > 700 for way_out in info.exits)]
        kits = [t.pos for t in info.targets if t.classname == "weapon_first_aid_kit_spawn"]
        info.starts = (entrances or survivors or kits
                       or [t.pos for t in info.targets])[:12]
        info.start_known = len(entrances) == 1
        if not info.starts:
            raise NavError("the map has no start and no items: add an info_player_start "
                           "in Hammer and recompile")
        if not info.start_known:
            info.warnings.append("no info_player_start: the start is a guess, "
                                 "so the start area will not be marked")
    if not any(e.get("classname") == "info_director" for e in bsp.entities):
        info.warnings.append("no info_director: the Director will not spawn "
                             "hordes or common infected")
    return info


def find_elevators(bsp: Bsp) -> List[Elevator]:
    """Cabins and their stops."""
    cabins: List[Elevator] = []
    heights: List[List[float]] = []  # where each cabin stops, in world coordinates
    for entity in bsp.entities:
        box = bsp.bounds(entity) if entity.get("classname") == "func_elevator" else None
        if box is None or max(box.maxs[0] - box.mins[0],
                              box.maxs[1] - box.mins[1]) > CABIN_LIMIT:
            continue
        origin = parse_vector(entity.get("origin", "0 0 0"))
        cabins.append(Elevator(entity["model"], origin, box, []))
        heights.append([parse_vector(entity[k])[2] for k in ("top", "bottom") if k in entity])
    for entity in bsp.entities:
        if entity.get("classname") != "info_elevator_floor" or not cabins:
            continue
        if "origin" not in entity:
            continue
        floor = parse_vector(entity["origin"])
        nearest = min(range(len(cabins)),
                      key=lambda i: distance(cabins[i].origin[:2], floor[:2]))
        if distance(cabins[nearest].origin[:2], floor[:2]) < CABIN_LIMIT:
            heights[nearest].append(floor[2])
    for cabin, zs in zip(cabins, heights):
        cabin.stops = [0.0]
        for z in zs:
            if all(abs(z - cabin.origin[2] - stop) > 16 for stop in cabin.stops):
                cabin.stops.append(z - cabin.origin[2])
    return cabins


def seed_points(info: MapInfo) -> List[Vec3]:
    """Where a new navmesh starts to grow, besides elevators: the map start, marked
    objects and both ends of each ladder."""
    points = list(info.starts) + info.walkables
    for ladder in info.ladders:
        for (cx, cy, _), (nx, ny) in ladder.faces[:2]:
            for side in (40, -40):
                for z in (ladder.box.mins[2], ladder.box.maxs[2]):
                    points.append((cx + nx*side, cy + ny*side, z + 24))
    return points


@dataclass
class Area:
    """A nav area, as the exploration in the game reports it."""
    center: Vec3
    size: Vec2
    stage: int       # 0: survivors cannot reach it; 1: they reach it from the start;
                     # 2: they reach it only from an item
    attributes: int  # spawn attributes
    low: Vec2 = field(init=False)   # corner with the lowest x and y
    high: Vec2 = field(init=False)  # corner with the highest x and y

    def __post_init__(self) -> None:
        (x, y, _), (sx, sy) = self.center, self.size
        self.low, self.high = (x - sx/2, y - sy/2), (x + sx/2, y + sy/2)

    @property
    def reached(self) -> bool:
        return self.stage != 0

    @property
    def key(self) -> AreaKey:
        """Identifies the area by its place and size, which survive renumbering."""
        return tuple(round(v) for v in self.center + self.size)


Areas = Dict[int, Area]  # by area id


def find_links(areas: Areas) -> List[Tuple[int, int]]:
    """Pairs of areas side by side that may need a jump or climb link between them.

    The game's generator only links areas a survivor can walk or jump between, and
    keeps a distance from ledges, so the top of a vehicle, a crate or a platform is
    left without a way up for the infected, and small gaps without a way across.
    Every pair of areas within JUMP_GAP of each other counts, whatever is around them,
    except those one above the other and those that touch at the same level (the
    generator links these). The game then measures the way across each pair.
    """
    size = 200.0
    grid: Dict[Cell, List[int]] = {}
    for k, area in areas.items():
        for i in range(int((area.low[0] - JUMP_GAP) // size),
                       int((area.high[0] + JUMP_GAP) // size) + 1):
            for j in range(int((area.low[1] - JUMP_GAP) // size),
                           int((area.high[1] + JUMP_GAP) // size) + 1):
                grid.setdefault((i, j), []).append(k)

    def around(k: int) -> Set[int]:
        area = areas[k]
        found: Set[int] = set()
        for i in range(int(area.low[0] // size), int(area.high[0] // size) + 1):
            for j in range(int(area.low[1] // size), int(area.high[1] // size) + 1):
                found.update(grid.get((i, j), ()))
        found.discard(k)
        return found

    def gap(a: Area, b: Area) -> float:
        return max(max(a.low[i] - b.high[i], b.low[i] - a.high[i]) for i in (0, 1))

    pairs = []
    for k, a in areas.items():
        for o in sorted(around(k)):
            if o < k:
                continue  # each pair once
            b = areas[o]
            width = gap(a, b)
            rise = abs(a.center[2] - b.center[2])
            if width < -1 or width > JUMP_GAP:
                continue  # one above the other, or too far apart
            if rise > CLIMB_HEIGHT + STEP_HEIGHT or (rise <= STEP_HEIGHT and width <= 1):
                continue
            pairs.append((k, o))
    return pairs


def link_pair(areas: Areas, a: int, b: int) -> List[float]:
    """[a, b, a x, a y, b x, b y, direction from a to b] for the game to measure.

    Start and end are the closest points of the two areas, slightly inside each one.
    """
    p, q = areas[a], areas[b]
    start: List[float] = []
    end: List[float] = []
    for i in (0, 1):
        s = min(max(q.center[i], p.low[i]), p.high[i])
        e = min(max(s, q.low[i]), q.high[i])
        s = min(max(e, p.low[i]), p.high[i])
        start.append(s + (p.center[i] - s) * min(1, 5 / max(abs(p.center[i] - s), 5)))
        end.append(e + (q.center[i] - e) * min(1, 5 / max(abs(q.center[i] - e), 5)))
    dx = max(p.low[0] - q.high[0], q.low[0] - p.high[0])
    dy = max(p.low[1] - q.high[1], q.low[1] - p.high[1])
    # Directions: 0 north (-y), 1 east (+x), 2 south (+y), 3 west (-x).
    if dx > dy:
        way = 1 if q.center[0] > p.center[0] else 3
    else:
        way = 2 if q.center[1] > p.center[1] else 0
    return [a, b, *start, *end, way]


def saferoom_areas(areas: Areas, start: Vec3, doors: Sequence[Vec3]) -> Set[int]:
    """Areas of the closed room around the start, or an empty set if it is open.

    Spreads over touching areas without crossing a saferoom door.
    """
    near = {k: area for k, area in areas.items()
            if distance(area.center[:2], start[:2]) < 1500
            and abs(area.center[2] - start[2]) < 300}
    room = {k for k, area in near.items()
            if all(abs(area.center[i] - start[i]) <= area.size[i]/2 + 20 for i in (0, 1))
            and abs(area.center[2] - start[2]) < 100}
    queue = list(room)
    while queue:
        a = near[queue.pop()]
        for k, b in near.items():
            if k in room or abs(a.center[2] - b.center[2]) > 40:
                continue
            # The edge both areas share, as a (thin) rectangle.
            low = [max(a.low[i], b.low[i]) for i in (0, 1)]
            high = [min(a.high[i], b.high[i]) for i in (0, 1)]
            overlap = sorted((high[0] - low[0], high[1] - low[1]))
            if overlap[0] < -1 or overlap[1] < 5:
                continue  # they do not touch
            if any(sum(max(low[i] - p[i], 0, p[i] - high[i]) ** 2 for i in (0, 1)) ** .5 < 50
                   and abs(p[2] - a.center[2]) < 110 for p in doors):
                continue  # a door stands on the edge
            room.add(k)
            queue.append(k)
        if sum(near[k].size[0] * near[k].size[1] for k in room) > SAFEROOM_LIMIT:
            return set()
    return room


def playable_cells(areas: Areas, margin: float) -> Optional[Set[Cell]]:
    """Grid cells within the margin of the areas survivors reach, or None to keep all."""
    playable = [area for area in areas.values() if area.reached]
    if margin <= 0 or not playable:
        return None
    filled: Set[Cell] = set()
    for area in playable:
        for i in range(int(area.low[0] // CELL), int(area.high[0] // CELL) + 1):
            for j in range(int(area.low[1] // CELL), int(area.high[1] // CELL) + 1):
                filled.add((i, j))
    reach = int(margin // CELL) + 1
    return {(i + a, j + b) for i, j in filled
            for a in range(-reach, reach + 1) for b in range(-reach, reach + 1)
            if (a*a + b*b) ** .5 * CELL <= margin + CELL}


def apply_rules(areas: Areas, info: MapInfo, margin: float,
                keep: Set[int]) -> Tuple[List[int], Dict[int, int]]:
    """Returns the areas to delete and the attributes to add to areas.

    Areas in "keep" are never deleted. The rules were checked against Valve's own
    navmeshes.
    """
    delete = []
    # Infected need the roofs and yards around the playable space, hence the margin.
    near = playable_cells(areas, margin)
    if near is not None:
        for k, area in areas.items():
            (x, y, _), (sx, sy) = area.center, area.size
            samples = ((int((x + sx*u) // CELL), int((y + sy*v) // CELL))
                       for u in (-.5, 0, .5) for v in (-.5, 0, .5))
            if k not in keep and not any(cell in near for cell in samples):
                delete.append(k)

    marks: Dict[int, int] = {}
    saferoom: Set[int] = set()

    def mark(k: int, attribute: int) -> None:
        marks[k] = marks.get(k, 0) | attribute

    if info.start_known:
        entrance_doors = [p for p in info.doors
                          if all(distance(p, way_out.center) > 500 for way_out in info.exits)]
        for start in info.starts:
            if any(distance(start, door) < SAFEROOM_RADIUS for door in entrance_doors):
                saferoom |= saferoom_areas(areas, start, entrance_doors)
        if not saferoom:
            for start in info.starts:
                for k, area in areas.items():
                    c, s = area.center, area.size
                    if (abs(c[0] - start[0]) <= s[0]/2 and abs(c[1] - start[1]) <= s[1]/2
                            and -16 < start[2] - c[2] < 100):
                        mark(k, START)
    if info.finales:
        # Valve marks nearly everything outside the saferoom on finale maps.
        deleted = set(delete)
        for k in areas:
            if k not in saferoom and k not in deleted:
                mark(k, FINALE)
    for way_out in info.exits:
        mins, maxs = way_out
        inside = {k for k, area in areas.items()
                  if mins[0] < area.center[0] < maxs[0] and mins[1] < area.center[1] < maxs[1]
                  and mins[2] - 40 < area.center[2] < maxs[2] + 8}
        if inside:
            middle = way_out.center
            core = min(inside, key=lambda k: distance(areas[k].center, middle))
            saferoom |= inside | saferoom_areas(areas, areas[core].center, info.doors)
    for k in saferoom:
        mark(k, CHECKPOINT)
    return [k for k in delete if k not in marks], marks


# --------------------------------------------------------------------------
# Scripts that run inside the game (VScript/Squirrel), kept in the vscripts folder
# --------------------------------------------------------------------------
def nut(*names: str) -> str:
    """Code of the named scripts of the vscripts folder, one after the other."""
    code = ""
    for name in names:
        path = SCRIPTS / f"{name}.nut"
        try:
            code += path.read_text(encoding="ascii")
        except OSError:
            raise NavError(f"cannot read {path}; keep the vscripts folder next to "
                           "this script") from None
        except UnicodeError:
            raise NavError(f"{path} must contain only ASCII characters") from None
    return code


def nut_value(value: object) -> str:
    """Squirrel literal of a Python value; tuples become vectors."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return "%.3f" % value
    if isinstance(value, str):
        return '"%s"' % value.replace("\\", "\\\\").replace('"', '\\"')
    if isinstance(value, tuple):
        return "Vector(%.3f,%.3f,%.3f)" % value
    if isinstance(value, list):
        return "[" + ",".join(map(nut_value, value)) + "]"
    if isinstance(value, dict):
        return "{" + ",".join(f"{k}={nut_value(v)}" for k, v in value.items()) + "}"
    raise TypeError(f"no Squirrel literal for {value!r}")


def nut_args(args: Dict[str, object]) -> str:
    """Code that puts the values in the table A that the scripts read.

    Long lists go in chunks, to keep each literal small.
    """
    code = "local A={};\n"
    for name, value in args.items():
        if isinstance(value, list) and len(value) > 400:
            code += f"A.{name} <- [];\n" + "".join(
                f"A.{name}.extend({nut_value(value[i:i + 400])});\n"
                for i in range(0, len(value), 400))
        else:
            code += f"A.{name} <- {nut_value(value)};\n"
    return code


# --------------------------------------------------------------------------
# Driving the game
# --------------------------------------------------------------------------
class Game:
    """Runs the game on a temporary copy of the map and cleans up afterwards."""

    def __init__(self, folder: Path, bsp: Path, timeout: float, launch: Sequence[str],
                 existing: Optional[Path] = None) -> None:
        """"launch" are extra game options; "existing" is a .nav to load and add to."""
        self.folder, self.bsp, self.timeout, self.existing = folder, bsp, timeout, existing
        self.launch = list(launch)
        self.exe = folder / "left4dead2.exe"
        self.maps = folder / "left4dead2" / "maps"
        self.log = folder / "left4dead2" / "console.log"
        self.scripts = folder / "left4dead2" / "scripts" / "vscripts"
        self.nav = self.maps / f"{TEMP}.nav"
        self.common = nut("common")  # read now, so a missing file stops before the game opens
        self.process: Optional[subprocess.Popen[bytes]] = None
        self.position = 0  # how much of the console log was read
        self.count = 0     # scripts run so far
        self.had_log = self.had_scripts = False
        self.started = time.time()

    def __enter__(self) -> Game:
        tasks = subprocess.run(["tasklist", "/FI", "IMAGENAME eq left4dead2.exe"],
                               capture_output=True, text=True, errors="replace").stdout
        if "left4dead2.exe" in tasks.lower():
            raise NavError("close Left 4 Dead 2 before running this script")
        self.had_log = self.log.exists()
        self.had_scripts = self.scripts.exists()
        self._clean_maps()
        shutil.copyfile(self.bsp, self.maps / f"{TEMP}.bsp")
        if self.existing:
            shutil.copyfile(self.existing, self.nav)
        self.scripts.mkdir(parents=True, exist_ok=True)
        self.position = self.log.stat().st_size if self.had_log else 0
        # -condebug writes console.log, which is how the script reads the results.
        self.process = subprocess.Popen(
            [str(self.exe), "-game", "left4dead2", "-insecure", "-console", "-condebug",
             *self.launch, "+sv_cheats", "1", "+map", TEMP], cwd=self.folder)
        return self

    def __exit__(self, error: Optional[type], *_: object) -> None:
        if error and self.log.exists():
            tail = self.log.read_bytes()[-6000:].decode("latin1")
            ERROR_LOG.write_text(tail, encoding="utf-8")
            print(f"  End of the game console saved to {ERROR_LOG}")
        try:
            self._quit()
        finally:
            for f in self.scripts.glob(f"{TEMP}_*.nut"):
                f.unlink()
            if not self.had_scripts and not any(self.scripts.iterdir()):
                self.scripts.rmdir()
            if not self.had_log:
                self.log.unlink(missing_ok=True)
            self._clean_maps()

    def _quit(self) -> None:
        """Asks the game to quit, and kills it if it does not."""
        if self.process is None or self.process.poll() is not None:
            return
        self._send("+quit")
        try:
            self.process.wait(20)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(10)

    def _clean_maps(self) -> None:
        for pattern in (f"{TEMP}.*", f"{TEMP}_nav.txt"):
            for f in self.maps.glob(pattern):
                f.unlink()

    def _send(self, *args: str) -> None:
        # -hijack hands the commands to the game that is already open.
        try:
            subprocess.run([str(self.exe), "-game", "left4dead2", "-hijack", *args],
                           cwd=self.folder, timeout=15,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            pass

    def run(self, code: str, **args: object) -> None:
        """Runs Squirrel code in the game; "args" become the fields of its table A."""
        self.count += 1
        name = f"{TEMP}_{self.count}"
        (self.scripts / f"{name}.nut").write_text(self.common + nut_args(args) + code,
                                                  encoding="ascii")
        self._send("+sv_cheats", "1", "+script_execute", name)

    def wait(self, pattern: str, step: str) -> Tuple[re.Match[str], str]:
        """Reads the console from the last position until the pattern shows up.

        Returns the match and the text up to it. The timeout only counts idle time:
        while the game prints, it is working.
        """
        started = reported = active = time.time()
        length = 0
        while True:
            text = self._read_console()
            match = re.search(pattern, text, re.M)
            if match:
                self.position += match.end()
                return match, text[:match.end()]
            self._check_failure(text, step)
            now = time.time()
            if len(text) > length:
                length, active = len(text), now
            if now - active > self.timeout:
                raise NavError(f"the game made no progress for {self.timeout:.0f}s while {step}")
            if now - reported > 20:
                reported = now
                phase = re.findall(r"^\s*(\w[\w -]+)\.\.\. *(\d+)%", text, re.M)
                detail = f": {phase[-1][0]} {phase[-1][1]}%" if phase else ""
                print(f"    ... {step}{detail} ({now - started:.0f}s)", flush=True)
            time.sleep(0.25)

    def _read_console(self) -> str:
        """What the game printed since the last match."""
        if not self.log.exists():
            return ""
        with open(self.log, "rb") as f:
            f.seek(self.position)
            return f.read().decode("latin1")

    def _check_failure(self, text: str, step: str) -> None:
        error = re.search(r"AN ERROR HAS OCCURED \[(.*?)\]|"
                          + TEMP + r"_\d+\.nut (line = .*error.*)", text)
        if error:
            raise NavError(f"script error inside the game: {error[1] or error[2]}")
        failure = re.search(r"map load failed.*|CModelLoader::Map_IsValid.*", text)
        if failure:
            raise NavError(f"the game could not open the map: {failure[0].strip()}")
        if self.process is not None and self.process.poll() is not None:
            dumps = [f for f in self.folder.glob("left4dead2_crash_*.mdmp")
                     if f.stat().st_mtime >= self.started]
            if dumps:
                dump = max(dumps, key=lambda f: f.stat().st_mtime)
                raise NavError(f"the game crashed while {step}; crash dump: {dump}")
            raise NavError(f"the game closed by itself while {step}")

    def reload(self) -> None:
        """Saves the navmesh and opens the map again, which rebuilds it from the file."""
        self.run('NG.cmd("nav_save"); NG.after(0.5, function() { NG.cmd("changelevel %s") })'
                 % TEMP)
        self.wait_loaded()

    def wait_loaded(self) -> None:
        self.wait(r"^Redownloading all lightmaps", "loading the map")
        time.sleep(2.5)

    def wait_generated(self, full: bool) -> None:
        self.wait(r"^Generation complete!", "generating areas")
        if full:
            self.wait_loaded()  # a full generation reloads the map
            return
        # Adding to a navmesh keeps the map open; make sure scripts run again.
        time.sleep(1)
        while True:
            self.run('printl("NG_READY");')
            match, _ = self.wait(r"^(NG_READY|Redownloading all lightmaps)",
                                 "reloading the map")
            if match[1] == "NG_READY":
                break
            time.sleep(2.5)
        # After adding, even nothing, the navmesh in memory can crash the game later, in
        # the analysis or when the map loads again (seen on a copy of Valve's Deadline 2
        # sample map, with "Bad nav area pointer"). Built again from the file, it does not.
        self.reload()

    def area_count(self) -> int:
        self.run('printl("NG_COUNT "+NavMesh.GetNavAreaCount());')
        match, _ = self.wait(r"^NG_COUNT (\d+)", "loading the navmesh")
        return int(match[1])


# --------------------------------------------------------------------------
# Steps inside the game
# --------------------------------------------------------------------------
def int_list(text: str) -> List[int]:
    return [int(x) for x in text.split()]


class Missing(NamedTuple):
    """What a look for missing navmesh found."""
    areas: int         # areas in the navmesh
    gaps: int          # required points with floor but no area
    surfaces: int      # surfaces without navmesh
    seeds: List[Vec3]  # where to generate next


def find_missing(game: Game, points: List[Vec3], cells: Optional[Set[Cell]],
                 tried: List[Vec3]) -> Missing:
    """Looks for points with floor but no area, and for surfaces without navmesh.

    Surfaces outside "cells" are left out, and so are seeds close to one already tried.
    """
    game.run(nut("find_gaps", "scan"), targets=points, step=SCAN_STEP, reach=SCAN_REACH,
             high=SCAN_HIGH, room=ROOM, width=SURFACE_WIDTH)
    gaps, _ = game.wait(r"^NG_GAPS (.*)$", "looking for gaps")
    total, _ = game.wait(r"^NG_AREAS (\d+)", "looking for gaps")
    _, text = game.wait(r"^NG_SCANNED (\d+)", "looking for surfaces without navmesh")
    surfaces = [vec3(float(x) for x in line.split())
                for line in re.findall(r"^NG_S (.+)$", text, re.M)]
    if cells is not None:
        surfaces = [p for p in surfaces if (int(p[0] // CELL), int(p[1] // CELL)) in cells]
    arealess = [points[i] for i in int_list(gaps[1])]
    seeds = [p for p in arealess + surfaces if all(distance(p, q) > 48 for q in tried)]
    return Missing(int(total[1]), len(arealess), len(surfaces), seeds)


def generate_areas(game: Game, info: MapInfo, seeds: List[Vec3], full: bool,
                   cells: Optional[Set[Cell]] = None) -> bool:
    """Generates from the seeds, then again wherever something still has no navmesh.

    A full generation replaces the navmesh. The passes after it, and all of them when
    "full" is false, only add areas where there are none. Returns whether any area was
    generated.
    """
    points = info.required_points()
    landings = [p for e in info.elevators for p in e.landing_points()] if full else []
    tried: List[Vec3] = []
    generated = False
    for attempt in range(1, 5):
        game.run(nut("generate"), points=seeds, stops=landings,
                 command="nav_generate" if full else "nav_generate_incremental",
                 tolerance=NEW_AREA_TOLERANCE)
        used, _ = game.wait(r"^NG_POINTS (\d+)", "marking seeds")
        if full or int(used[1]):
            game.wait_generated(full)
            generated = True
        full, landings = False, []  # the next passes only add
        tried += seeds
        missing = find_missing(game, points, cells, tried)
        print(f"  Pass {attempt}: {missing.areas} areas from {used[1]} seeds; "
              f"without navmesh: {missing.gaps} target(s), {missing.surfaces} surface(s)",
              flush=True)
        seeds = missing.seeds
        if not seeds:
            break
    return generated


def register_ladders(game: Game, ladders: List[Ladder]) -> int:
    """Registers the ladders the navmesh does not have yet; returns how many."""
    game.run(nut("ladders"), ladders=[
        {"mn": ladder.box.mins, "mx": ladder.box.maxs,
         "faces": [{"c": face.center, "n": (*face.normal, 0.0)} for face in ladder.faces]}
        for ladder in ladders])
    result, _ = game.wait(r"^NG_LADDERS (-?\d+) \|(.*)$", "registering ladders")
    for i in int_list(result[2]):
        print("  WARNING: could not register the ladder at (%.0f %.0f %.0f)"
              % ladders[i].box.center)
    return max(int(result[1]), 0)


def draw_cabins(game: Game, elevators: List[Elevator]) -> int:
    """Adds an area to each cabin at each stop; returns how many were drawn."""
    cabins = []
    for elevator in elevators:
        mins, maxs = elevator.box
        half = [(maxs[i] - mins[i]) / 2 for i in (0, 1)]
        # The area stays a little away from the walls of the cabin.
        hx, hy = (max(h - 10, h * .7) for h in half)
        cabins.append({"model": elevator.model, "p": elevator.cabin_points()[0],
                       "stops": elevator.stops, "hx": hx, "hy": hy,
                       "ox": half[0], "oy": half[1]})
    game.run(nut("elevators"), elevators=cabins)
    drawn, _ = game.wait(r"^NG_DRAWN (\d+)", "covering elevator stops")
    print(f"  Added navmesh to the cabin at {drawn[1]} elevator stop(s)")
    return int(drawn[1])


class Links(NamedTuple):
    """Links added between areas side by side."""
    climbs: int  # up a wall, for the infected
    jumps: int   # up a little or across a gap, for everyone
    drops: int   # down from a ledge


def add_links(game: Game, areas: Areas) -> Links:
    """Adds the jumps and climbs the generator left out."""
    pairs = find_links(areas)
    if not pairs:
        return Links(0, 0, 0)
    game.run(nut("links"), pairs=[link_pair(areas, a, b) for a, b in pairs],
             step=STEP_HEIGHT, jump=JUMP_HEIGHT, climb=CLIMB_HEIGHT)
    match, _ = game.wait(r"^NG_LINKED (\d+) (\d+) (\d+)", "linking jumps and climbs")
    return Links(*(int(x) for x in match.groups()))


@dataclass
class Exploration:
    areas: Areas
    start_ok: bool         # the start is on the navmesh
    floorless: List[int]   # targets (indexes in MapInfo.targets) without floor
    routeless: List[int]   # targets survivors may be unable to reach from the start


def explore(game: Game, info: MapInfo) -> Exploration:
    """Walks the navmesh as survivors would and reads every area."""
    stops = [elevator.cabin_points() for elevator in info.elevators]
    game.run(nut("explore"), targets=[target.pos for target in info.targets],
             starts=info.starts, elevators=stops,
             exact=[i for i, target in enumerate(info.targets)
                    if target.classname == WALKABLE])
    step = "exploring the map"
    stopless, _ = game.wait(r"^NG_STOPLESS (.*)$", step)
    for pair in stopless[1].split():
        i, j = (int(x) for x in pair.split(":"))
        print("  WARNING: no floor at the elevator stop at (%.0f %.0f %.0f)" % stops[i][j])
    start, _ = game.wait(r"^NG_START (\d+)", step)
    floorless, _ = game.wait(r"^NG_FLOORLESS (.*)$", step)
    routeless, _ = game.wait(r"^NG_ROUTELESS (.*)$", step)
    total, text = game.wait(r"^NG_EXPLORED (\d+)", step)
    areas: Areas = {}
    for line in re.findall(r"^NG_A (.+)$", text, re.M):
        v = line.split()
        areas[int(v[0])] = Area(center=vec3(float(x) for x in v[1:4]),
                                size=(float(v[4]), float(v[5])),
                                stage=int(v[6]), attributes=int(v[7]))
    if not areas or len(areas) != int(total[1]):
        raise NavError(f"read only {len(areas)} of {total[1]} areas")
    return Exploration(areas, start[1] != "0", int_list(floorless[1]), int_list(routeless[1]))


class Totals(NamedTuple):
    """What the saved navmesh has."""
    areas: int
    ladders: int
    starts: int     # areas marked as start
    saferooms: int  # areas marked as saferoom
    finales: int    # areas marked as finale


def save_navmesh(game: Game, areas: Areas, delete: List[int], marks: Dict[int, int],
                 fast: bool, analyze_again: bool) -> Totals:
    """Deletes and marks areas, saves the navmesh and reloads the map."""
    game.run(nut("apply"), remove=delete, marks=[list(m) for m in marks.items()],
             quick=int(fast),
             last_command="nav_analyze" if analyze_again else f"changelevel {TEMP}")
    left, _ = game.wait(r"^NG_REMAINING (\d+)", "applying the rules")
    remaining = int(left[1])
    print(f"  Removed {len(areas) - remaining} areas far from the playable space", flush=True)
    if remaining != len(areas) - len(delete):
        print(f"  WARNING: expected {len(areas) - len(delete)} areas, got {remaining}")
    game.wait(r"^NG_SAVED", "saving")
    if analyze_again:
        game.wait(r"^Generation complete!", "running the final analysis")
    # The map has reloaded, so this reports what was really written to the file.
    game.wait_loaded()
    game.run(nut("summary"))
    match, _ = game.wait(r"^NG_TOTAL (\d+) (\d+) (\d+) (\d+) (\d+)", "checking the result")
    totals = Totals(*(int(x) for x in match.groups()))
    if totals.areas == 0 or not game.nav.exists():
        raise NavError("the game did not save any area")
    return totals


# --------------------------------------------------------------------------
# Main flow
# --------------------------------------------------------------------------
@dataclass
class Options:
    regenerate: bool  # ignore the existing .nav
    fast: bool        # skip the final full analysis
    margin: float     # how much to keep around the playable space
    dry_run: bool     # only analyze the map
    timeout: float    # seconds without progress before giving up
    launch: List[str] = field(default_factory=list)  # extra options to open the game


def nav_header(path: Path) -> Tuple[bool, Optional[int]]:
    """(analyzed, size of the .bsp it was made from) of a .nav file."""
    data = path.read_bytes()[:17]
    if len(data) < 17 or struct.unpack_from("<I", data)[0] != 0xFEEDFACE:
        return False, None
    return bool(data[16]), struct.unpack_from("<I", data, 12)[0]


def connections(game: Game) -> List[Tuple[int, int, int]]:
    """Every connection of the navmesh: (area, area it leads to, direction)."""
    game.run(nut("connections"))
    _, text = game.wait(r"^NG_CONNECTIONS \d+", "reading the connections")
    found = []
    for line in re.findall(r"^NG_C (.+)$", text, re.M):
        area, *links = line.split()
        for link in links:
            direction, other = link.split(":")
            found.append((int(area), int(other), int(direction)))
    return found


def add_missing(game: Game, info: MapInfo,
                margin: float) -> Tuple[Set[AreaKey], Optional[Exploration]]:
    """Adds navmesh where the loaded one has none; the areas already there stay as they
    are, and so do their connections.

    Returns the keys of the loaded areas and their exploration, or None in its place
    when areas were added, since then the exploration has to be done again.
    """
    exploration = explore(game, info)
    kept = {area.key for area in exploration.areas.values()}
    print(f"  Loaded the existing navmesh ({len(kept)} areas); adding what is missing")
    cells = playable_cells(exploration.areas, margin)
    missing = find_missing(game, info.required_points(), cells, [])
    print(f"  Without navmesh: {missing.gaps} target(s), {missing.surfaces} surface(s)",
          flush=True)
    if missing.seeds:
        # Where the generator works, it removes connections across gaps, even when it adds
        # no area: jumps, climbs and drops, and any made by hand. They are put back.
        before = connections(game)
        if generate_areas(game, info, missing.seeds, False, cells):
            game.run(nut("reconnect"), links=[list(c) for c in before])
            game.wait(r"^NG_RECONNECTED", "restoring connections")
            return kept, None
    return kept, exploration


def write_output(nav: Path, output: Path) -> None:
    """Copies the saved navmesh to output; a different older file is kept as a backup."""
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and output.read_bytes() != nav.read_bytes():
        backup = output.with_name(f"{output.name}.{time.strftime('%Y%m%d-%H%M%S')}.bak")
        output.replace(backup)
        print(f"  Previous file kept as {backup.name}")
    shutil.copyfile(nav, output)


def generate(folder: Path, bsp: Path, output: Path, options: Options) -> None:
    """Builds the navmesh of the compiled map, or adds to the one in output."""
    info = analyze(Bsp(bsp))
    print(f"  Found {len(info.starts)} start(s), {len(info.targets)} target(s), "
          f"{len(info.ladders)} brush ladder(s), {len(info.elevators)} elevator(s), "
          f"{len(info.walkables)} marked object(s), {len(info.exits)} exit(s), "
          f"{len(info.finales)} finale(s)")
    for warning in info.warnings:
        print(f"  WARNING: {warning}")
    if options.dry_run:
        return

    extend = output.is_file() and not options.regenerate
    with Game(folder, bsp, options.timeout, options.launch,
              output if extend else None) as game:
        print("  Opening the game (leave its window alone)...", flush=True)
        game.wait_loaded()
        kept: Optional[Set[AreaKey]] = None  # areas of the loaded navmesh
        exploration: Optional[Exploration] = None
        if extend and game.area_count():
            kept, exploration = add_missing(game, info, options.margin)
        else:
            if extend:
                print("  WARNING: the existing .nav could not be loaded; building a new one")
            else:
                print("  Building the navmesh from scratch")
            generate_areas(game, info, seed_points(info), True)
        ladders = register_ladders(game, info.ladders) if info.ladders else 0
        drawn = draw_cabins(game, info.elevators) if info.elevators else 0
        if exploration is None or ladders or drawn:
            exploration = explore(game, info)
        links = add_links(game, exploration.areas)
        if sum(links):
            exploration = explore(game, info)
        print(f"  Added {links.climbs} climb(s) for the infected, {links.jumps} jump(s) and "
              f"{links.drops} drop(s) between areas", flush=True)

        areas = exploration.areas
        keep = set() if kept is None else {k for k, area in areas.items() if area.key in kept}
        delete, marks = apply_rules(areas, info, options.margin, keep)
        marks = {k: m for k, m in marks.items() if m & ~areas[k].attributes}  # only new ones
        added = len(areas) - len(keep) - len(delete)
        if kept is None:
            # Areas drawn by hand have no visibility data yet, even in fast mode.
            analyze_again = drawn > 0 or not options.fast
        else:
            analyzed, bsp_size = nav_header(output)
            changed = bool(added or ladders or drawn or sum(links) or marks or delete
                           or bsp_size != bsp.stat().st_size)
            # The game saves a changed navmesh without its analysis.
            analyze_again = not options.fast and (changed or not analyzed)
            print(f"  New: {added} area(s), {ladders} ladder(s), {drawn} elevator stop(s), "
                  f"{len(marks)} area(s) to mark", flush=True)
            if not (changed or analyze_again):
                report(info, exploration)
                print(f"Nothing to add: {output} already covers the map ({len(areas)} areas)")
                return
        totals = save_navmesh(game, areas, delete, marks, options.fast, analyze_again)
        write_output(game.nav, output)

    print(f"  Marked {totals.starts} start, {totals.saferooms} saferoom and "
          f"{totals.finales} finale area(s)")
    report(info, exploration)
    print(f"Done: {output} ({totals.areas} areas, {totals.ladders} ladder(s))")


def report(info: MapInfo, exploration: Exploration) -> None:
    """Lists what survivors may be unable to reach."""
    if not exploration.start_ok:
        print("  WARNING: the start is outside the navmesh")
    for reason, found in (("no floor", exploration.floorless),
                          ("no route from the start", exploration.routeless)):
        for i in found[:15]:
            target = info.targets[i]
            print("  CHECK: %s at (%.0f %.0f %.0f): %s"
                  % (target.classname, *target.pos, reason))
        if len(found) > 15:
            print(f"  ... and {len(found) - 15} more with {reason}")
    if exploration.start_ok and not exploration.floorless and not exploration.routeless:
        print("  Every target can be reached from the start")


# --------------------------------------------------------------------------
# Settings of this machine (l4d2_navgen.ini)
# --------------------------------------------------------------------------
class Tool(NamedTuple):
    name: str             # vbsp, vvis or vrad
    path: Optional[Path]  # None skips this step
    options: List[str]


@dataclass
class Config:
    """Where things are on this machine. Relative paths start at the game folder."""
    game: Optional[Path] = None  # None: found through Steam
    launch: List[str] = field(default_factory=lambda: [
        "-novid", "-windowed", "-w", "1024", "-h", "576"])
    timeout: float = 300
    sources: List[Path] = field(default_factory=lambda: [Path("sdk_content/mapsrc")])
    maps: Path = Path("left4dead2/maps")
    tools: List[Tool] = field(default_factory=lambda: [
        Tool("vbsp", Path("bin/vbsp.exe"), []),
        Tool("vvis", Path("bin/vvis.exe"), ["-fast"]),
        Tool("vrad", Path("bin/vrad.exe"), ["-fast", "-bounce", "2", "-noextra"])])


CONFIG_KEYS: Dict[str, Tuple[str, ...]] = {
    "game": ("folder", "launch_options", "timeout"),
    "maps": ("sources", "compiled"),
    "compile": ("vbsp", "vbsp_options", "vvis", "vvis_options", "vrad", "vrad_options"),
}


def config_path(text: str) -> Path:
    """A path from the settings: quotes removed, ~ and %VARIABLES% expanded."""
    return Path(os.path.expandvars(os.path.expanduser(text.strip().strip('"'))))


def split_options(text: str) -> List[str]:
    """Command line options: quotes group words, backslashes are kept as they are."""
    lexer = shlex.shlex(text, posix=True)
    lexer.whitespace_split, lexer.escape, lexer.commenters = True, "", ""
    return list(lexer)


def read_config(path: Optional[Path]) -> Config:
    """Reads the settings file. Without one, and for every missing key, the defaults
    fit a Steam install."""
    if path is None:
        if not CONFIG.is_file():
            return Config()
        path = CONFIG
    elif not path.is_file():
        raise NavError(f"settings file not found: {path}")
    parser = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=("#", ";"))
    try:
        with open(path, encoding="utf-8-sig") as f:  # Notepad may add a BOM
            parser.read_file(f)
    except configparser.Error as e:
        raise NavError(f"cannot read the settings: {e}") from None
    for section in parser.sections():
        if section not in CONFIG_KEYS:
            raise NavError(f"{path}: unknown section [{section}]; expected "
                           + ", ".join(f"[{s}]" for s in CONFIG_KEYS))
        for key in parser[section]:
            if key not in CONFIG_KEYS[section]:
                raise NavError(f"{path}: unknown key '{key}' in [{section}]; expected "
                               + ", ".join(CONFIG_KEYS[section]))

    def get(section: str, key: str) -> Optional[str]:
        """The value without spaces around it, or None when the key is missing."""
        text = parser.get(section, key, fallback=None)
        return None if text is None else text.strip()

    def options(section: str, key: str, default: List[str]) -> List[str]:
        text = get(section, key)
        if text is None:
            return default
        try:
            return split_options(text)
        except ValueError:
            raise NavError(f"{path}: [{section}] {key} has an unclosed quote") from None

    config = Config()
    text = get("game", "folder")
    if text:
        config.game = path.resolve().parent / config_path(text)  # starts at this file
    config.launch = options("game", "launch_options", config.launch)
    text = get("game", "timeout")
    if text:
        try:
            config.timeout = float(text)
        except ValueError:
            config.timeout = 0
        if not config.timeout > 0:
            raise NavError(f"{path}: [game] timeout must be a number of seconds above 0")
    text = get("maps", "sources")
    if text is not None:
        config.sources = [config_path(line) for line in text.splitlines() if line.strip()]
    text = get("maps", "compiled")
    if text:
        config.maps = config_path(text)
    tools = []
    for tool in config.tools:
        exe = get("compile", tool.name)
        if exe == "" and tool.name == "vbsp":
            raise NavError(f"{path}: [compile] vbsp cannot be empty")
        if exe is not None:
            tool = tool._replace(path=config_path(exe) if exe else None)
        key = f"{tool.name}_options"
        tools.append(tool._replace(options=options("compile", key, tool.options)))
    config.tools = tools
    return config


# --------------------------------------------------------------------------
# Finding the game and the map
# --------------------------------------------------------------------------
def find_game() -> Path:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = Path(winreg.QueryValueEx(key, "SteamPath")[0])
    except OSError:
        raise NavError(f"Steam not found; set [game] folder in {CONFIG.name} "
                       "or use --game-dir") from None
    libraries = [steam]
    vdf = steam / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        text = vdf.read_text(encoding="utf-8", errors="replace")
        libraries += [Path(p.replace("\\\\", "\\"))
                      for p in re.findall(r'"path"\s+"(.+?)"', text)]
    for library in libraries:
        game = library / "steamapps" / "common" / "Left 4 Dead 2"
        if (game / "left4dead2.exe").exists():
            return game.resolve()
    raise NavError(f"Left 4 Dead 2 not found; set [game] folder in {CONFIG.name} "
                   "or use --game-dir")


def game_folder(given: Optional[Path]) -> Path:
    folder = (given or find_game()).resolve()
    if not (folder / "left4dead2.exe").is_file():
        raise NavError(f"left4dead2.exe not found in {folder}")
    return folder


def find_map(sources: Sequence[Path], compiled: Path, name: str) -> Path:
    """Accepts a path to a .vmf or a .bsp, or the name of a map: its .vmf in one of the
    source folders, or else its .bsp in the compiled maps folder."""
    path = Path(name)
    folders = {".vmf": list(sources), ".bsp": [compiled]}
    wanted = ([path] if path.suffix.lower() in folders
              else [path.with_name(path.name + suffix) for suffix in folders])
    looked: List[Path] = []
    for file in wanted:
        places = folders[file.suffix.lower()]
        for candidate in (file, *(folder / file for folder in places)):
            if candidate.is_file():
                return candidate.resolve()
        looked += places
    text = "".join(f"\n    {folder}" for folder in looked)
    raise NavError(f"map not found: {' or '.join(map(str, wanted))}\n"
                   f"  Looked in the current folder and in:{text}")


# --------------------------------------------------------------------------
# Compiling
# --------------------------------------------------------------------------
KEY_VALUE = re.compile(r'^"([^"]*)"\s+"([^"]*)"')
# Lines of a compiler's output that tell what went wrong.
PROBLEM = re.compile(r"error|could not|couldn't|can't|cannot|unable|fail|fatal|leak|"
                     r"exceed|too many|max_map|invalid|missing", re.I)
INSTANCE_HELP = (
    "  The file of a func_instance is relative to the folder of the .vmf that uses it (or\n"
    "  to a maps folder above it). If the .vmf was copied or moved out of its folder,\n"
    "  compile the original, or copy its instances along with it.")


def vmf_instances(vmf: Path) -> List[str]:
    """The files of the func_instance entities of a .vmf, as written in it."""
    files: List[str] = []
    names: List[str] = []             # open blocks, such as entity, solid, editor
    blocks: List[Dict[str, str]] = []  # their keys
    name = ""
    with open(vmf, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            match = KEY_VALUE.match(line)
            if match:
                if blocks:
                    blocks[-1][match[1].lower()] = match[2]
            elif line == "{":
                names.append(name)
                blocks.append({})
            elif line == "}":
                if blocks:
                    keys = blocks.pop()
                    if (names.pop() == "entity" and keys.get("classname") == "func_instance"
                            and keys.get("file")):
                        files.append(keys["file"])
            elif line:
                name = line.lower()
    return files


def find_instance(name: str, user: Path, top: Path) -> Optional[Path]:
    """Where vbsp finds an instance used by "user", in the map "top": next to the file
    that uses it, or in a maps folder above it (Valve Developer Community, func_instance)."""
    path = Path(name.strip())
    names = {path, path.with_name(path.name + ".vmf"), path.with_suffix(".vmf")}
    folders = [user.parent, top.parent]
    folders += [p for p in (*user.parents, *top.parents) if p.name.lower() == "maps"]
    for folder in folders:
        for candidate in names:
            if candidate.suffix.lower() == ".vmf" and (folder / candidate).is_file():
                return (folder / candidate).resolve()
    return None


def check_instances(vmf: Path) -> None:
    """Stops before compiling when an instance is missing, with the reason; vbsp only
    says it could not open the file."""
    missing: Dict[Path, List[str]] = {}  # file that uses them: instances it misses
    seen = {vmf.resolve()}
    todo = [vmf.resolve()]
    while todo:
        user = todo.pop()
        for name in vmf_instances(user):
            found = find_instance(name, user, vmf)
            if found is None:
                missing.setdefault(user, []).append(name)
            elif found not in seen:  # instances inside instances
                seen.add(found)
                todo.append(found)
    if not missing:
        return
    text = "the map uses instances that do not exist, so vbsp cannot compile it\n"
    for user, names in missing.items():
        text += f"  {user.name}, in {user.parent}, uses:\n"
        text += "".join(f"    {name}\n" for name in sorted(set(names)))
    raise NavError(text + INSTANCE_HELP)


def compile_failure(tool: str, output: str) -> NavError:
    """The error of a failed compiler: the lines that tell why, and the whole output in
    the error log."""
    ERROR_LOG.write_text(output, encoding="utf-8")
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    problems = [line for line in lines if PROBLEM.search(line)] or lines[-6:]
    text = f"{tool} could not compile the map:\n" + "".join(
        f"    {line}\n" for line in problems[-8:])
    if any("instance" in line.lower() for line in problems):
        text += INSTANCE_HELP + "\n"
    return NavError(text + f"  The whole output of {tool} is in {ERROR_LOG.resolve()}")


def clean_compile(vmf: Path) -> None:
    for f in vmf.parent.glob(f"{TEMP}.*"):
        f.unlink()


def compile_map(folder: Path, vmf: Path, tools: Sequence[Tool]) -> Path:
    """Compiles a temporary copy next to the .vmf, so relative instances still resolve."""
    steps = [(tool.name, folder / tool.path, tool.options) for tool in tools if tool.path]
    for name, exe, _ in steps:
        if not exe.is_file():
            raise NavError(f"{name} not found: {exe} (see [compile] in {CONFIG.name})")
    check_instances(vmf)
    clean_compile(vmf)
    source = vmf.with_name(f"{TEMP}.vmf")
    shutil.copyfile(vmf, source)
    base = source.with_suffix("")
    for tool, exe, tool_options in steps:
        print(f"  Compiling: {tool}...", flush=True)
        result = subprocess.run(
            [str(exe), *tool_options, "-game", str(folder / "left4dead2"), str(base)],
            cwd=exe.parent, capture_output=True, text=True, errors="replace")
        if tool == "vbsp":
            if result.returncode or not base.with_suffix(".bsp").exists():
                raise compile_failure(tool, result.stdout + result.stderr)
            if "leaked" in result.stdout.lower():
                print("  WARNING: the map has a leak; fix it in Hammer")
        elif result.returncode:
            # Without visibility or lighting the navmesh can still be generated.
            print(f"  WARNING: {tool} failed; continuing without it")
    return base.with_suffix(".bsp")


def version() -> str:
    """The tag the programs were built from or, running from a checkout, what git says."""
    here = Path(__file__).resolve().parent
    try:
        return (here / "VERSION").read_text(encoding="utf-8").strip()  # made by the build
    except OSError:
        pass
    try:
        described = subprocess.run(
            ["git", "describe", "--tags", "--always", "--dirty"], cwd=here,
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        described = ""
    return described or "dev"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate the navigation mesh (.nav) of a Left 4 Dead 2 map.")
    parser.add_argument("--version", action="version", version=f"l4d2_navgen {version()}")
    parser.add_argument("map",
                        help="path to the .vmf or the .bsp, or the name of a map: its .vmf "
                             "in the source folders (default: sdk_content/mapsrc), or else "
                             "its .bsp in the game's maps folder")
    parser.add_argument("-o", "--output", type=Path, metavar="FILE",
                        help="output .nav file (default: next to the .bsp; for a .vmf, in "
                             "the game's maps folder)")
    parser.add_argument("--regenerate", action="store_true",
                        help="ignore the existing .nav and build everything from scratch")
    parser.add_argument("--fast", action="store_true",
                        help="skip the final full analysis; good while the map is still "
                             "changing")
    parser.add_argument("--margin", type=float, default=1500, metavar="UNITS",
                        help="how much to keep around the playable space; 0 keeps "
                             "everything (default: 1500)")
    parser.add_argument("--dry-run", action="store_true",
                        help="only analyze the map; do not open the game or write the .nav")
    parser.add_argument("--game-dir", type=Path, metavar="DIR",
                        help="Left 4 Dead 2 folder (default: from the settings, or found "
                             "through Steam)")
    parser.add_argument("--timeout", type=float, metavar="SECONDS",
                        help="give up when the game shows no progress for this long "
                             "(default: from the settings, or 300)")
    parser.add_argument("--config", type=Path, metavar="FILE",
                        help=f"settings of this machine (default: {CONFIG.name} next to "
                             "this script, if there is one)")
    args = parser.parse_args()
    try:
        config = read_config(args.config)
        options = Options(regenerate=args.regenerate, fast=args.fast, margin=args.margin,
                          dry_run=args.dry_run, launch=config.launch,
                          timeout=config.timeout if args.timeout is None else args.timeout)
        folder = game_folder(args.game_dir or config.game)
        source = find_map([folder / source for source in config.sources],
                          folder / config.maps, args.map)
        vmf = source if source.suffix.lower() == ".vmf" else None
        bsp = folder / config.maps / f"{source.stem}.bsp" if vmf else source
        output: Path = (args.output or bsp.with_suffix(".nav")).resolve()
        if output.suffix.lower() != ".nav":
            raise NavError("the output file must end in .nav")
        if OFFICIAL.match(output.stem) and folder in output.parents:
            raise NavError("this would replace the navmesh of an official map; use -o")
        print(f"{source.name} -> {output}")
        if vmf is None:
            generate(folder, bsp, output, options)
        elif bsp.is_file() and bsp.stat().st_mtime >= vmf.stat().st_mtime:
            print("  Using the compiled map that is already in the game")
            generate(folder, bsp, output, options)
        else:
            try:
                generate(folder, compile_map(folder, vmf, config.tools), output, options)
            finally:
                clean_compile(vmf)
    except (NavError, OSError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
