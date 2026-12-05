# constants.py
WIDTH, HEIGHT = 1280, 720  # Keep the window size fixed.
WORLD_WIDTH, WORLD_HEIGHT = 1280 * 4, 720 * 4  # Full world-map dimensions.
FPS = 60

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
HOUSE_ENTRY_SPOT = (300, 70)
HOUSE_UZI_POS = (600, 103)
HOUSE_UZI_RADIUS = 28

# City garage interaction point on the map.
GARAGE_POS = (7991, 2338)
GARAGE_RADIUS = 100
NPC_TRAFFIC_LIMIT = 26
NPC_RESPAWN_SECONDS = 60.0
NPC_PEDESTRIAN_LIMIT = 14

# Quest-giver marker letters (GTA-style). Copper = "C" for the first mission.
QUEST_MARKER_LETTERS = {
    "atom": "A",
    "copper": "C",
    "cesium": "Cs",
    "platinum": "P",
}

# Mission 01 — "Нічна доставка". All coordinates are real walkable points on the
# existing map, verified against world/vyshneve_collision.png.
NIGHT_DELIVERY_COPPER_POS = (GARAGE_POS[0] - 100, GARAGE_POS[1] - 10)
NIGHT_DELIVERY_ROADSIDE_POS = (9867, 4942)
NIGHT_DELIVERY_BANDIT_POSITIONS = (
    (9967, 4862),
    (10027, 4862),
    (9967, 4982),
    (10087, 4982),
)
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
