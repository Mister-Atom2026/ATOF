import pygame


def test_copper_companion_matches_atom_geometry_with_own_color():
    atom = pygame.image.load("characters/atom.png")
    copper = pygame.image.load("characters/copper_companion.png")
    assert copper.get_size() == atom.get_size()
    colors = {
        (223, 113, 38, 255): (255, 133, 0, 255),
        (0, 0, 0, 255): (0, 0, 0, 255),
        (255, 255, 255, 255): (255, 255, 255, 255),
    }
    for y in range(atom.get_height()):
        for x in range(atom.get_width()):
            pixel = tuple(atom.get_at((x, y)))
            actual = tuple(copper.get_at((x, y)))
            if pixel[3] == 0:
                assert actual[3] == 0
            else:
                assert actual == colors[pixel]


def test_companion_uses_dedicated_sprite(monkeypatch):
    import engine

    pygame.display.init()
    pygame.display.set_mode((1, 1))
    paths = []
    original = engine.load_image

    def record_image(path, **kwargs):
        paths.append(path)
        return original(path, **kwargs)

    monkeypatch.setattr(engine, "load_image", record_image)
    companion = engine.CompanionAI((0, 0))
    assert companion.original_image is not None
    assert paths == ["characters/copper_companion.png"]
