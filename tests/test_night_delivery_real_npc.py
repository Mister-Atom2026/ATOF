from types import SimpleNamespace

import pygame
import engine
import night_delivery


def test_ambush_updates_real_officer():
    mission = night_delivery.NightDeliveryMission(
        copper_sprite=pygame.Surface((16, 16)), bandit_factory=engine.HostileOfficer,
        create_projectile=lambda *args, **kwargs: None,
        game_font=None, small_font=None, title_font=None,
        stage=night_delivery.NightDeliveryMission.STAGE_AMBUSH,
    )
    mission._update_copper_ai = lambda *args: None
    mission._bandits_prepared = True
    mission.bandits = [engine.HostileOfficer((100, 100))]
    mask = pygame.Surface((800, 800))
    mask.fill("white")
    mission.update(
        1, atom=SimpleNamespace(pos=pygame.Vector2(300, 100)),
        car=SimpleNamespace(pos=pygame.Vector2()), in_car=False,
        wanted=engine.WantedLevel(), projectiles=[], weapons=None, col_mask=mask,
    )
    assert mission.bandits[0].ai_state == "combat"
