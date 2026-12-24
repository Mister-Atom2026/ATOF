import pygame
import engine
import night_delivery


def test_ambush_real_officer_passes_stage():
    pygame.init()
    pygame.display.set_mode((1, 1))
    mission = night_delivery.NightDeliveryMission(
        copper_sprite=pygame.Surface((16, 16)), bandit_factory=engine.HostileOfficer,
        create_projectile=engine.create_projectile, game_font=None, small_font=None,
        title_font=None, companion=engine.CompanionAI((100, 400)),
        navigator=engine.WorldNavigator(), stage=night_delivery.NightDeliveryMission.STAGE_AMBUSH)
    mission._bandits_prepared = True
    mission.bandits = [engine.HostileOfficer((100, 100))]
    mask = pygame.Surface((800, 800))
    mask.fill("white")
    player, car = engine.Player(300, 100), engine.Car(500, 500)
    args = dict(atom=player, car=car, in_car=False, wanted=engine.WantedLevel(),
                projectiles=[], weapons=None, col_mask=mask)
    mission.update(1, **args)
    assert mission.bandits[0].ai_state == "combat"
    mission.bandits[0].is_alive = False
    mission.update(1, **args)
    assert mission._copper_waiting_for_player
    player.pos.update(mission.copper_pos)
    mission.update(1, **args)
    while mission.dialogue:
        mission._advance_dialogue()
    assert mission.stage == mission.STAGE_CHASE
