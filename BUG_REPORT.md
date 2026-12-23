# ATOF AI QA Bug Report

- Generated: 2026-12-19 17:52:29 UTC
- Tester: autonomous headless AI QA (`ai_qa_tester.py`)
- Game launch: `ATOF_AI_QA=1 SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy`
- Scenario: spawn -> exit house -> C/E -> check Midi -> GPS to gun shop -> eliminate enemies -> return to Atom house door -> enter and pick up UZI -> exit
- Runtime: 24.2s
- Final stage: PICKUP_UZI
- Result: in_progress

## Findings

### 1. [HIGH] Possible softlock (player stuck)

- Time: 2026-12-19 17:52:29 UTC
- Details: Move command active but player moved < 5.0px for > 3.0s. pos=(7706.3,2454.9), stage=PICKUP_UZI
- Game state: `CITY` | Stage: `PICKUP_UZI` | In car: `False`
- Atom: `{'x': 7706.291318534458, 'y': 2454.8646648457734}` | Midi: `{'x': 7700.0, 'y': 2500.0}` | Distance to Midi: `45.571692621476934`
- GPS target: `{'x': 300.0, 'y': 70.0}` | Alive enemies: `0`
- Repro steps:
  1. Запустити гру в режимі ATOF_AI_QA=1 (headless, без вікна).
  2. Довести сценарій до фази: pickup_uzi.
  3. Дати команду руху до цілі.
  4. Перевірити, чи координати Атома змінюються.
  5. Спостерігати стан у /tmp/atof_qa_state.json та кадр /tmp/atof_qa_frame.jpg.

