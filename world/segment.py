from world.location_type import LocationType


class Segment:
    def __init__(self, gx, gy, biome, seed, location_type=None, poi=None):
        self.gx = gx
        self.gy = gy
        self.biome = biome
        self.seed = seed
        self.local_map = None
        self.explored = False
        self.cleared = False
        self.location_type = location_type or LocationType.WILD
        self.poi = poi
        # --- Гидрография и дороги ---
        self.river = False
        self.lake = False
        self.crossing = False  # брод или мост
        self.bridge = False
        self.road = False
        self.opened_props: set[tuple[str, int, int]] = set()
        self.depleted_resources: set[tuple[int, int]] = set()
        # Состояние деревни: peaceful | hostile | destroyed.
        self.village_state = "peaceful"

    def get_local_map(
        self,
        neighbors=None,
        player_state=None,
        road_dirs=None,
        river_axis=None,
    ):
        if self.local_map is None:
            from world.local_map import generate_local_map

            self.local_map = generate_local_map(
                self.biome,
                self.seed,
                neighbors=neighbors,
                location_type=self.location_type,
                player_state=player_state,
                road_dirs=road_dirs,
                bridge=self.bridge,
                river_axis=river_axis,
            )
        return self.local_map

    def reset_if_unfinished(self):
        """Квест-локация без выполнения цели сбрасывается при выходе."""
        if self.location_type.is_quest and not self.cleared:
            self.local_map = None
