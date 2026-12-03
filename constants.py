# constants.py
WIDTH, HEIGHT = 1280, 720  # Keep the window size fixed.
WORLD_WIDTH, WORLD_HEIGHT = 1280 * 4, 720 * 4  # Full world-map dimensions.
FPS = 60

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
