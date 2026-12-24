import pygame

import engine
import night_delivery


def test_ambush_updates_real_officer_and_advances():
    companion = engine.CompanionAI((100, 400))
    mission = night_delivery.NightDeliveryMission(
        copper_sprite=pygame.Surface((16, 16)), bandit_factory=engine.HostileOfficer,
        create_projectile=engine.create_projectile,
        game_font=None, small_font=None, title_font=None,
        companion=companion, navigator=engine.WorldNavigator(),
        stage=night_delivery.NightDeliveryMission.STAGE_AMBUSH,
    )
    mission._bandits_prepared = True
    mission.bandits = [engine.HostileOfficer((100, 100))]
    mask = pygame.Surface((800, 800))
    mask.fill("white")
    player = engine.Player(300, 100)
    car = engine.Car(500, 500)
    wanted = engine.WantedLevel()
    mission.update(
        1, atom=player, car=car, in_car=False, wanted=wanted,
        projectiles=[], weapons=None, col_mask=mask,
    )
    assert mission.bandits[0].ai_state == "combat"
    mission.bandits[0].is_alive = False
    mission.update(
        1, atom=player, car=car, in_car=False, wanted=wanted,
        projectiles=[], weapons=None, col_mask=mask,
    )
    assert mission.dialogue is None
    assert mission._copper_waiting_for_player
    player.pos.update(mission.copper_pos)
    mission.update(
        1, atom=player, car=car, in_car=False, wanted=wanted,
        projectiles=[], weapons=None, col_mask=mask,
    )
    assert mission.dialogue is not None
    for _ in range(len(mission.dialogue)):
        mission._advance_dialogue()
    assert mission.stage == mission.STAGE_CHASE
