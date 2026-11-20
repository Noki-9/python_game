import math
import random

from core.config import CHUNK_SIZE, LOCAL_H, LOCAL_W, TILE_SIZE
from core.noise import ValueNoise
from models.resource_node import ResourceNode
from models.world_object import WorldObject
from world.biome import Biome
from world.location_type import LocationType

WALL_TILES = {"water", "rock", "house_wall"}
ROAD_TILES = {"road", "bridge_h", "bridge_v"}
BRIDGE_TILES = {"bridge_h", "bridge_v"}
ROAD_WIDTH = 2

VEGETATION_TILES = {"tree", "cactus"}
SOLID_OBJECTS = {"cactus"}

GROUND_BY_BIOME = {
    Biome.PLAINS: "grass",
    Biome.FOREST: "grass",
    Biome.DESERT: "sand",
    Biome.TUNDRA: "snow",
    Biome.MOUNTAIN: "rock",
    Biome.OCEAN: "sand",
}

TRANSITION_WIDTH = 12
WATER_DEPTH = 3
NOISE_AMPLITUDE = 6


class LocalMap:
    def __init__(
        self, width, height, biome, tiles, spawn_tile, props=None, objects=None
    ):
        self.width = width
        self.height = height
        self.biome = biome
        self.tiles = tiles
        self.spawn_tile = spawn_tile
        self.props = props or []
        self.objects = objects or []
        self.object_grid = [[None] * width for _ in range(height)]
        for obj in self.objects:
            self.object_grid[obj.ty][obj.tx] = obj
        self._solid_object_tiles = {
            (obj.tx, obj.ty) for obj in self.objects if obj.solid
        }
        self.walls_by_chunk = {}
        self._build_walls_index()

    def _add_wall(self, tx, ty, pg):
        chunk = (tx // CHUNK_SIZE, ty // CHUNK_SIZE)
        rect = pg.Rect(tx * TILE_SIZE, ty * TILE_SIZE, TILE_SIZE, TILE_SIZE)
        self.walls_by_chunk.setdefault(chunk, []).append(rect)

    def _build_walls_index(self):
        import pygame as pg

        for ty in range(self.height):
            row = self.tiles[ty]
            for tx in range(self.width):
                if row[tx] in WALL_TILES:
                    self._add_wall(tx, ty, pg)
        for tx, ty in self._solid_object_tiles:
            self._add_wall(tx, ty, pg)

    def is_walkable(self, tx, ty):
        if not (0 <= tx < self.width and 0 <= ty < self.height):
            return False
        if (tx, ty) in self._solid_object_tiles:
            return False
        return self.tiles[ty][tx] not in WALL_TILES

    def has_object(self, tx, ty):
        if not (0 <= tx < self.width and 0 <= ty < self.height):
            return False
        return self.object_grid[ty][tx] is not None

    def walls_near(self, px, py, radius_px=128):
        cx0 = int((px - radius_px) // (CHUNK_SIZE * TILE_SIZE))
        cy0 = int((py - radius_px) // (CHUNK_SIZE * TILE_SIZE))
        cx1 = int((px + radius_px) // (CHUNK_SIZE * TILE_SIZE))
        cy1 = int((py + radius_px) // (CHUNK_SIZE * TILE_SIZE))
        result = []
        for cy in range(cy0, cy1 + 1):
            for cx in range(cx0, cx1 + 1):
                chunk = self.walls_by_chunk.get((cx, cy))
                if chunk:
                    result.extend(chunk)
        return result


# ---------- Переходы биомов ----------

_DIR_OFFSET = {"n": 0.0, "s": 500.0, "w": 1000.0, "e": 1500.0}


def _distance_to_edge(x, y, w, h, direction):
    if direction == "n":
        return y
    if direction == "s":
        return h - 1 - y
    if direction == "w":
        return x
    if direction == "e":
        return w - 1 - x
    return 999


def _edge_ranges(direction, w, h, max_depth):
    max_depth = int(max_depth) + 2
    if direction == "n":
        return range(min(h, max_depth)), range(w)
    if direction == "s":
        return range(max(0, h - max_depth), h), range(w)
    if direction == "w":
        return range(h), range(min(w, max_depth))
    if direction == "e":
        return range(h), range(max(0, w - max_depth), w)
    return range(0), range(0)


def _noisy_distance(x, y, w, h, direction, noise):
    d = _distance_to_edge(x, y, w, h, direction)
    off = _DIR_OFFSET[direction]
    n = noise.fbm(x * 0.12 + off, y * 0.12 + off, octaves=4)
    return d + (n - 0.5) * NOISE_AMPLITUDE * 2


def _transition_ocean(tiles, w, h, direction, rng, noise):
    max_depth = TRANSITION_WIDTH + NOISE_AMPLITUDE + 2
    ys, xs = _edge_ranges(direction, w, h, max_depth)
    for y in ys:
        for x in xs:
            nd = _noisy_distance(x, y, w, h, direction, noise)
            if nd < WATER_DEPTH:
                tiles[y][x] = "water"
            elif nd < TRANSITION_WIDTH:
                if tiles[y][x] not in ("water", "rock"):
                    tiles[y][x] = "sand"
    for y in ys:
        for x in xs:
            if tiles[y][x] == "sand" and rng.random() < 0.04:
                tiles[y][x] = "rock"


def _transition_scatter(
    tiles, w, h, direction, rng, noise, tile, width_scale, probability, allowed_sources
):
    max_depth = (TRANSITION_WIDTH * width_scale) + NOISE_AMPLITUDE + 2
    ys, xs = _edge_ranges(direction, w, h, max_depth)
    limit = TRANSITION_WIDTH * width_scale
    for y in ys:
        for x in xs:
            nd = _noisy_distance(x, y, w, h, direction, noise)
            if nd < limit:
                if tiles[y][x] in allowed_sources and rng.random() < probability:
                    tiles[y][x] = tile


def _apply_transition(tiles, w, h, direction, neighbor_biome, rng, noise):
    if neighbor_biome == Biome.OCEAN:
        _transition_ocean(tiles, w, h, direction, rng, noise)
    elif neighbor_biome == Biome.MOUNTAIN:
        _transition_scatter(
            tiles,
            w,
            h,
            direction,
            rng,
            noise,
            "rock",
            0.7,
            0.85,
            {"grass", "sand", "snow", "tree"},
        )
    elif neighbor_biome == Biome.DESERT:
        _transition_scatter(
            tiles, w, h, direction, rng, noise, "sand", 0.9, 1.0, {"grass", "snow"}
        )
    elif neighbor_biome == Biome.TUNDRA:
        _transition_scatter(
            tiles, w, h, direction, rng, noise, "snow", 0.9, 1.0, {"grass", "sand"}
        )
    elif neighbor_biome == Biome.FOREST:
        _transition_scatter(
            tiles,
            w,
            h,
            direction,
            rng,
            noise,
            "tree",
            0.6,
            0.4,
            {"grass", "sand", "snow"},
        )
    elif neighbor_biome == Biome.PLAINS:
        _transition_scatter(
            tiles,
            w,
            h,
            direction,
            rng,
            noise,
            "grass",
            0.4,
            0.25,
            {"sand", "snow", "rock"},
        )


# Деревья/кактусы здесь задают плотность растительности: после генерации
# _extract_vegetation выносит их из тайлов в отдельные объекты.
FILLERS = {
    Biome.PLAINS: [("grass", 0.90), ("tree", 0.08), ("rock", 0.02)],
    Biome.FOREST: [("grass", 0.55), ("tree", 0.40), ("rock", 0.05)],
    Biome.DESERT: [("sand", 0.80), ("cactus", 0.15), ("rock", 0.05)],
    Biome.TUNDRA: [("snow", 0.75), ("rock", 0.20), ("tree", 0.05)],
    Biome.MOUNTAIN: [("rock", 0.95), ("snow", 0.05)],
    Biome.OCEAN: [("water", 1.0)],
}


# ---------- Генерация локаций по типу ----------


def _apply_village(tiles, w, h, rng):
    cx, cy = w // 2, h // 2
    plaza_r = 12

    # Площадь
    for dy in range(-plaza_r, plaza_r + 1):
        for dx in range(-plaza_r, plaza_r + 1):
            x, y = cx + dx, cy + dy
            if 0 <= x < w and 0 <= y < h:
                tiles[y][x] = "grass"

    # Дороги-крест
    for i in range(-45, 46):
        x = cx + i
        if 0 <= x < w:
            tiles[cy][x] = "road"
        y = cy + i
        if 0 <= y < h:
            tiles[y][cx] = "road"

    # Дома — в квадрантах (не пересекают площадь и дороги)
    houses = []
    attempts = 0
    while len(houses) < 7 and attempts < 120:
        attempts += 1
        hw = rng.randint(5, 8)
        hh = rng.randint(4, 6)
        hx = rng.randint(3, w - hw - 3)
        hy = rng.randint(3, h - hh - 3)

        # Не пересекается с площадью
        if (
            hx <= cx + plaza_r + 2
            and hx + hw >= cx - plaza_r - 2
            and hy <= cy + plaza_r + 2
            and hy + hh >= cy - plaza_r - 2
        ):
            continue

        # Не пересекает дороги
        if hx <= cx <= hx + hw:
            continue
        if hy <= cy <= hy + hh:
            continue

        # Не пересекается с другим домом (мин. зазор 2 тайла)
        overlap = False
        for ox, oy, ow, oh in houses:
            if not (
                hx + hw + 2 < ox
                or ox + ow + 2 < hx
                or hy + hh + 2 < oy
                or oy + oh + 2 < hy
            ):
                overlap = True
                break
        if overlap:
            continue

        # Строим
        for dy in range(hh):
            for dx in range(hw):
                if dy in (0, hh - 1) or dx in (0, hw - 1):
                    tiles[hy + dy][hx + dx] = "house_wall"
                else:
                    tiles[hy + dy][hx + dx] = "house_floor"
        door_x = hx + hw // 2
        tiles[hy + hh - 1][door_x] = "door"
        houses.append((hx, hy, hw, hh))


def _line_tiles(x0, y0, x1, y1):
    """Целые точки линии (алгоритм Брезенхэма) для дорожного полотна."""
    dx = abs(x1 - x0)
    dy = -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    x, y = x0, y0
    while True:
        yield x, y
        if x == x1 and y == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x += sx
        if e2 <= dx:
            err += dx
            y += sy


def _stamp_road(tiles, w, h, tx, ty, bridge, bridge_horizontal):
    """Кладёт клетку дороги. Вода становится мостом, если он разрешён."""
    for oy in range(ROAD_WIDTH):
        for ox in range(ROAD_WIDTH):
            x, y = tx + ox, ty + oy
            if not (0 <= x < w and 0 <= y < h):
                continue
            tile = tiles[y][x]
            if tile in ("house_wall", "house_floor", "door"):
                continue
            if tile == "water":
                if bridge:
                    tiles[y][x] = (
                        "bridge_h" if bridge_horizontal else "bridge_v"
                    )
                continue
            if tile in BRIDGE_TILES:
                continue
            tiles[y][x] = "road"


def _apply_local_road(
    tiles, w, h, road_dirs, bridge, river_axis, rng
):
    """Рисует дорогу от краёв карты к центру и мосты через воду."""
    dirs = set(road_dirs or ())
    if bridge:
        # Мост должен пересекать реку целиком, даже если дорога кончается здесь.
        if "n" in dirs or "s" in dirs:
            dirs.update(("n", "s"))
        else:
            dirs.update(("w", "e"))
    if not dirs:
        dirs = {"w", "e"}

    cx, cy = w // 2, h // 2
    # Небольшой сдвиг делает дорогу естественнее, но края остаются в центре.
    lane_x = min(w - ROAD_WIDTH - 1, max(1, cx + rng.randint(-2, 2)))
    lane_y = min(h - ROAD_WIDTH - 1, max(1, cy + rng.randint(-2, 2)))
    bridge_horizontal = river_axis != "h"

    starts = {
        "n": (lane_x, 0),
        "s": (lane_x, h - 1),
        "w": (0, lane_y),
        "e": (w - 1, lane_y),
    }
    for direction in sorted(dirs):
        if direction not in starts:
            continue
        x0, y0 = starts[direction]
        for tx, ty in _line_tiles(x0, y0, lane_x, lane_y):
            _stamp_road(
                tiles, w, h, tx, ty, bridge, bridge_horizontal
            )


def _apply_river(tiles, w, h, rng, axis):
    """Река на локальной карте: полоса воды поперёк дороги."""
    phase = rng.uniform(0.0, math.tau)
    amplitude = rng.uniform(1.5, 3.5)
    thickness = rng.randint(5, 7)
    half = thickness // 2

    if axis == "h":
        base = h // 2
        for x in range(w):
            offset = int(math.sin(x * 0.09 + phase) * amplitude)
            center = base + offset
            for y in range(center - half, center + half + 1):
                if 0 <= y < h:
                    tiles[y][x] = "water"
    else:
        base = w // 2
        for y in range(h):
            offset = int(math.sin(y * 0.09 + phase) * amplitude)
            center = base + offset
            for x in range(center - half, center + half + 1):
                if 0 <= x < w:
                    tiles[y][x] = "water"


def _apply_quest_site(tiles, w, h, rng):
    cx, cy = w // 2, h // 2
    radius = 20
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            x, y = cx + dx, cy + dy
            if not (0 <= x < w and 0 <= y < h):
                continue
            d2 = dx * dx + dy * dy
            if d2 < 100 or d2 < radius * radius and rng.random() < 0.4:
                tiles[y][x] = "stone"


def _find_spawn_near(tiles, cx, cy, w, h, ground, blocked=None, max_r=60):
    blocked = blocked or set()
    for r in range(max_r):
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if max(abs(dx), abs(dy)) != r:
                    continue
                x, y = cx + dx, cy + dy
                if 0 <= x < w and 0 <= y < h:
                    if tiles[y][x] not in WALL_TILES and (x, y) not in blocked:
                        return (x, y)
    # Крайний случай — расчищаем центр
    for dy in range(-1, 2):
        for dx in range(-1, 2):
            x, y = cx + dx, cy + dy
            if 0 <= x < w and 0 <= y < h:
                tiles[y][x] = ground
    return (cx, cy)


def _extract_vegetation(tiles, w, h, ground):
    """Выносит деревья и кактусы из тайлов в отдельные объекты."""
    objects = []
    for ty in range(h):
        row = tiles[ty]
        for tx in range(w):
            kind = row[tx]
            if kind not in VEGETATION_TILES:
                continue
            objects.append((kind, tx, ty))
            row[tx] = "sand" if kind == "cactus" else ground
    return objects


RESOURCE_COUNTS = {
    Biome.FOREST: {"herb": 6, "log": 5, "ore": 1, "stone": 1},
    Biome.PLAINS: {"herb": 5, "log": 3, "ore": 1, "stone": 2},
    Biome.DESERT: {"herb": 1, "ore": 3, "log": 1, "stone": 2},
    Biome.TUNDRA: {"herb": 2, "ore": 3, "log": 2, "stone": 3},
    Biome.MOUNTAIN: {"herb": 1, "ore": 7, "log": 1, "stone": 6},
    Biome.OCEAN: {},
}


def _make_resources(tiles, w, h, biome, location_type, rng, blocked):
    """Собираемые ресурсы: руда, травы, дерево. В деревнях их нет."""
    if location_type.is_settlement:
        return []
    counts = RESOURCE_COUNTS.get(biome, {})
    if not counts:
        return []

    occupied = set(blocked)
    cx, cy = w // 2, h // 2
    nodes = []

    for kind, count in counts.items():
        if location_type.is_quest:
            count = max(1, count // 2)
        for _ in range(count):
            for _attempt in range(120):
                tx = rng.randint(6, w - 7)
                ty = rng.randint(6, h - 7)
                if (tx, ty) in occupied:
                    continue
                if tiles[ty][tx] in WALL_TILES or tiles[ty][tx] in ROAD_TILES:
                    continue
                if abs(tx - cx) < 8 and abs(ty - cy) < 8:
                    continue
                occupied.add((tx, ty))
                nodes.append(
                    ResourceNode(
                        kind,
                        tx * TILE_SIZE,
                        ty * TILE_SIZE,
                        variant=rng.randrange(3),
                        amount=rng.randint(1, 3),
                    )
                )
                break
    return nodes


def _make_props(tiles, w, h, biome, location_type, rng, blocked=None):
    """Декоративные объекты локации: алтари, костры, сундуки, руины."""
    cx, cy = w // 2, h // 2
    props = []
    occupied = set()
    blocked = set(blocked or ())

    def free(tx, ty, margin=2):
        if not (margin <= tx < w - margin and margin <= ty < h - margin):
            return False
        if tiles[ty][tx] in WALL_TILES or tiles[ty][tx] in ROAD_TILES or (tx, ty) in blocked:
            return False
        for ox, oy in occupied:
            if abs(ox - tx) < 3 and abs(oy - ty) < 3:
                return False
        return True

    def add(kind, tx, ty):
        if free(tx, ty):
            props.append((kind, tx, ty))
            occupied.add((tx, ty))
            return True
        return False

    if location_type.is_settlement:
        add("campfire", cx + 3, cy + 3)
        add("well", cx - 4, cy + 4)
        add("crate", cx + 6, cy - 3)
        add("crate", cx - 6, cy - 4)
        add("brazier", cx + 4, cy + 4)
    elif location_type.is_quest:
        add("altar", cx, cy)
        add("brazier", cx - 5, cy - 2)
        add("brazier", cx + 5, cy - 2)
        add("ruins", cx - 8, cy + 5)
        add("ruins", cx + 9, cy + 4)
        add("chest", cx + 4, cy + 4)
        if biome == Biome.MOUNTAIN:
            add("cave", cx - 12, cy - 9)
        if rng.random() < 0.6:
            add("grave", cx + 11, cy - 6)
    else:
        roll = rng.random()
        if biome == Biome.MOUNTAIN and roll < 0.45:
            add("cave", rng.randint(20, w - 20), rng.randint(20, h - 20))
        elif roll < 0.22:
            add("ruins", rng.randint(20, w - 20), rng.randint(20, h - 20))
        elif roll < 0.34:
            add("chest", rng.randint(20, w - 20), rng.randint(20, h - 20))
        elif roll < 0.44:
            add("campfire", rng.randint(20, w - 20), rng.randint(20, h - 20))
        if rng.random() < 0.25:
            add("grave", rng.randint(20, w - 20), rng.randint(20, h - 20))
    return props


def generate_local_map(
    biome,
    seed,
    neighbors=None,
    location_type=LocationType.WILD,
    player_state=None,
    road_dirs=None,
    bridge=False,
    river_axis=None,
):
    rng = random.Random(seed + 7919)
    noise = ValueNoise(seed + 7777)
    w, h = LOCAL_W, LOCAL_H

    weights = FILLERS[biome]
    ids = [t for t, _ in weights]
    probs = [p for _, p in weights]

    tiles = [rng.choices(ids, weights=probs, k=w) for _ in range(h)]

    # Переходы биомов
    if neighbors and biome != Biome.OCEAN:
        for direction, nbr_biome in neighbors.items():
            if nbr_biome is None or nbr_biome == biome:
                continue
            _apply_transition(tiles, w, h, direction, nbr_biome, rng, noise)

    cx, cy = w // 2, h // 2
    fallback_ground = "sand" if biome == Biome.OCEAN else "grass"

    # Тип локации
    spawn_tile = None
    if location_type.is_settlement:
        _apply_village(tiles, w, h, rng)
        spawn_tile = (cx, cy)
    elif location_type.is_quest:
        _apply_quest_site(tiles, w, h, rng)
        spawn_tx, spawn_ty = cx, cy + 15
        for dy in range(-1, 2):
            for dx in range(-1, 2):
                x, y = spawn_tx + dx, spawn_ty + dy
                if 0 <= x < w and 0 <= y < h:
                    tiles[y][x] = "stone"
        spawn_tile = (spawn_tx, spawn_ty)

    # Река и дорога/мост из мира. В деревнях уже есть дорожный крест,
    # поэтому дорогу там повторно не рисуем.
    if bridge:
        _apply_river(tiles, w, h, rng, river_axis or "h")
    if not location_type.is_settlement and (road_dirs or bridge):
        _apply_local_road(
            tiles, w, h, road_dirs or (), bridge, river_axis, rng
        )

    # Деревья и кактусы становятся отдельными объектами, земля под ними — обычный тайл.
    objects = [
        WorldObject(
            kind,
            tx * TILE_SIZE,
            ty * TILE_SIZE,
            variant=(tx * 73856093 ^ ty * 19349663) & 0x7FFFFFFF,
            solid=kind in SOLID_OBJECTS,
        )
        for kind, tx, ty in _extract_vegetation(
            tiles, w, h, GROUND_BY_BIOME.get(biome, "grass")
        )
    ]
    object_tiles = {(obj.tx, obj.ty) for obj in objects}

    if spawn_tile is None:
        spawn_tile = _find_spawn_near(
            tiles, cx, cy, w, h, fallback_ground, blocked=object_tiles
        )

    props = _make_props(
        tiles, w, h, biome, location_type, rng, blocked=object_tiles
    )
    prop_tiles = {(tx, ty) for _kind, tx, ty in props}

    resources = _make_resources(
        tiles,
        w,
        h,
        biome,
        location_type,
        rng,
        blocked=object_tiles | prop_tiles,
    )
    objects.extend(resources)

    return LocalMap(
        w, h, biome, tiles, spawn_tile, props=props, objects=objects
    )
