# constants.py
WIDTH, HEIGHT = 1280, 720  # Keep the window size fixed.
WORLD_WIDTH, WORLD_HEIGHT = 1280 * 4, 720 * 4  # Full world-map dimensions.
FPS = 60

# Semantic game version, checked against GitHub Releases at startup.
GAME_VERSION = "1.0.0-rc"

# Measured reload-audio lengths used when the mixer is unavailable.
WEAPON_RELOAD_TIME_FALLBACKS = {
	"pistol": 1.550023,
	"uzi": 2.828367,
	"shotgun": 4.148503,
	"rifle": 1.654626,
	"machinegun": 2.350023,
}

# Collision and navigation mask paths.
MAP_MINI = "vyshneve_map.png"
MAP_COLLISION = "vyshneve_collision.png"

# Colors used by the game logic.
C_WALL = (136, 0, 21)   # Red represents a wall.
C_ROAD = (255, 242, 0)  # Yellow represents the main road.
C_DIRT = (185, 122, 87) # Brown represents the dirt road.

# House sleep spot position.
HOUSE_SLEEP_SPOT = (147, 156)
HOUSE_SLEEP_RADIUS = 24
# City coordinates on the front porch and just outside it.
HOUSE_CITY_ENTRY_POS = (7722, 2314)
HOUSE_CITY_EXIT_POS = (7722, 2296)
HOUSE_ENTRY_RADIUS = 48
# Interior coordinates, just inside the green exit area in ch_home/him.png.
HOUSE_ENTRY_SPOT = (300, 48)
HOUSE_UZI_POS = (600, 103)
HOUSE_UZI_RADIUS = 28

# City garage interaction point on the map.
GARAGE_POS = (7991, 2338)
GARAGE_RADIUS = 100

# Gun shop entrance (main doors), in world coordinates. Shared by the gun-shop
# interaction, the GPS/radar marker and mission 01 ("Нічна доставка") objective
# and ambush spawn, so they always stay glued to the real entrance.
GUNSHOP_POS = (10027, 4902)
GUNSHOP_RADIUS = 80
TRAFFIC_NODES = {
    "A": {"pos": (7713, 6680), "next": ["B"]},
    "B": {"pos": (11835, 6680), "next": ["C", "G"]},
    "C": {"pos": (11835, 7526), "next": ["D", "E"]},
    "D": {"pos": (7713, 7526), "next": ["A"]},
    "E": {"pos": (11835, 8791), "next": ["F"]},
    "F": {"pos": (7713, 8791), "next": ["D"]},
    "G": {"pos": (12001, 5332), "next": ["H"]},
    "H": {"pos": (15116, 5342), "next": ["I"]},
    "I": {"pos": (15087, 6722), "next": ["K"]},
    "K": {"pos": (13417, 6737), "next": ["L"]},
    "L": {"pos": (13391, 10383), "next": ["M"]},
    "M": {"pos": (7333, 10381), "next": ["N"]},
    "N": {"pos": (7334, 6891), "next": ["A"]},
    "A1": {"pos": (7660, 6464), "next": ["B1"]},
    "B1": {"pos": (7568, 7742), "next": ["C1", "E1"]},
    "C1": {"pos": (12011, 7717), "next": ["D1"]},
    "D1": {"pos": (11975, 6454), "next": ["A1"]},
    "E1": {"pos": (7584, 8999), "next": ["F1"]},
    "F1": {"pos": (11962, 8990), "next": ["C1"]},
}

NPC_TRAFFIC_LIMIT = 8
NPC_TRAFFIC_PATROL_CHANCE = 0.25
NPC_RESPAWN_SECONDS = 4.0
NPC_TRAFFIC_MIN_SPACING = 320.0
NPC_JUNCTION_YIELD_DISTANCE = 150.0
NPC_DEADLOCK_SECONDS = 2.5
NPC_PEDESTRIAN_LIMIT = 0

# Quest-giver marker letters (GTA-style). Copper = "C" for the first mission.
QUEST_MARKER_LETTERS = {
    "atom": "A",
    "copper": "C",
    "cesium": "Cs",
    "platinum": "P",
}

# Mission 01 — "Нічна доставка". All coordinates are real walkable points on the
# existing map, verified against world/vyshneve_collision.png.
# Copper waits at (7700, 2500) - ~300px from garage (7991, 2338) to avoid
# overlapping [E] prompts with garage interaction (GARAGE_RADIUS=100).
NIGHT_DELIVERY_COPPER_POS = (7842, 2311)
NIGHT_DELIVERY_HOUSE_ENTRY_POS = (7723, 2320)
# Mission target: the gun-shop entrance itself (GUNSHOP_POS). Used for the
# objective marker, the yellow radar/GPS marker and the Stage-DRIVE trigger.
NIGHT_DELIVERY_ROADSIDE_POS = GUNSHOP_POS
# Bandits spawn smartly on the sidewalk inside this disk around the gun-shop
# entrance: a random point is accepted only when it is collision-free and not
# occupied by another bandit (see NightDeliveryMission._pick_bandit_spawn).
NIGHT_DELIVERY_BANDIT_SPAWN_CENTER = GUNSHOP_POS
NIGHT_DELIVERY_BANDIT_SPAWN_RADIUS = 100
NIGHT_DELIVERY_BANDIT_COUNT = 4
NIGHT_DELIVERY_BANDIT_MIN_SEPARATION = 34
NIGHT_DELIVERY_GARAGE_POS = (7991, 2338)
NIGHT_DELIVERY_INTERACTION_RADIUS = 100
NIGHT_DELIVERY_REWARD = 500

# Lightweight per-model vehicle tuning shared by player and traffic physics.
VEHICLE_CONFIGS = {
	"sport": {
		"mass": 1450.0, "acceleration": 1.12, "braking": 0.96,
		"tire_grip": 1.08, "drive_type": "RWD", "has_abs": True,
	},
	"stolen-sedan": {
		"mass": 1720.0, "acceleration": 0.92, "braking": 1.08,
		"tire_grip": 0.92, "drive_type": "FWD", "has_abs": True,
	},
	"stolen-police": {
		"mass": 1900.0, "acceleration": 0.88, "braking": 1.16,
		"tire_grip": 0.86, "drive_type": "AWD", "has_abs": True,
	},
	"pursuit": {
		"mass": 1950.0, "acceleration": 0.90, "braking": 1.14,
		"tire_grip": 0.90, "drive_type": "AWD", "has_abs": True,
	},
	"heavy": {
		"mass": 2300.0, "acceleration": 0.76, "braking": 0.88,
		"tire_grip": 0.72, "drive_type": "RWD", "has_abs": False,
	},
	"sedan": {
		"mass": 1700.0, "acceleration": 0.90, "braking": 1.00,
		"tire_grip": 0.90, "drive_type": "FWD", "has_abs": True,
	},
}
