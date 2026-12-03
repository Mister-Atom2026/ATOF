# ATOF
Game About Mister Atom

## Versions

- **v0.9.1-beta.7 — Beta 7:** vehicle and pedestrian collision fixes, improved traffic/police behavior, persistent weapon pickup, gun-shop upgrades, and reload audio.
- **v0.9.1-alpha.8 — Alpha 8:** startup crash fix for the in-game radio constructor.
- **v0.9.1-alpha.7 — Alpha 7:** parked car collisions and the starter pistol restored.
- **v0.9.1-alpha.6 — Alpha 6:** in-game radio restored with a radio HUD widget.
- **v0.9.0-alpha.6 — Alpha 6:** car theft/traffic preservation, readable prompts, plain radar, vehicle physics, fines/bribes, UI polish.
- **v0.9.0-alpha.5 — Alpha 5:** menu-only music, 12-step tutorial, trunk access rules, glass UI, quest/story foundation.
- **v0.9.0-alpha.4 — Alpha 4:** bundled Inter font, modern weapon wheel, prompt polish (tag corrected to `85c61df`).

## Pre-release 0.9.1 Beta 7

### Changed

- **Vehicle and pedestrian simulation.** All road vehicles collide with each other and map geometry; pedestrians avoid walls and vehicles and use sidewalk/crosswalk routes. Traffic uses obstacle sensors, intersection reservations and unstick behavior.
- **Police and wanted system.** Police pursuit respects line of sight and obstacles; witnessed collisions and gunshots affect fines/wanted level, and the wanted HUD retains the five-star indicator.
- **Weapons and gun shop.** Added the Uzi pickup, Borzik MK2 catalog entry, one-time weapon upgrades, bounded ammo purchases, and weapon-specific reload sounds whose duration drives reload timing.
- Existing UI styling, menus, fonts, radar and speedometer are unchanged in this build.

## Pre-release 0.9.1 Alpha 8

### Fixed

- **Startup crash with the in-game radio.** The launcher passed an audio-settings argument that the engine radio wrapper does not accept, so starting a game failed with `TypeError: GameRadio.__init__() got an unexpected keyword argument 'audio_settings'`. The wrapper already wires audio settings internally; the extra argument is removed. A regression test now constructs the radio the same way the game does.

## Pre-release 0.9.1 Alpha 7

### Fixed

- **Parked cars are solid again.** Cars left behind after a hijack are now included in vehicle and pedestrian collision checks. They no longer behave like part of the map: you can crash into them, they block movement, and their trunk interaction works as before. This applies each time you abandon one stolen car and take another.
- **Starter pistol in older saves.** Legacy saves stored only one weapon, so switching to a shotgun or rifle silently dropped the Mathew 37. Such saves now restore the pistol with its default 7/30 ammo while keeping the weapon you were carrying.

## Pre-release 0.9.1 Alpha 6

### Fixed

- **In-game radio.** Radio stations now play during gameplay again (Asphalt FM, Night Shift 88, НРК). Press **4** in a car to turn the radio on/off and **5** to switch to the next station. The live playlist clock keeps running while tuned away, switching stations resumes at the current position, and volume follows the music setting. The main-menu theme remains separate.

### Changed

- **Radio widget.** A compact glass HUD panel in the car shows the station, genre, current track and key hints.
- **Vehicle physics.** Grip, rain/ice, handbrake, drift, collision sliding, realistic traffic speeds and braking, obstacle avoidance, and weather grip for all traffic.

## Pre-release 0.9.0 Alpha 6

### Fixed

- **Cars disappearing when hijacking.** Previously the car you arrived in (especially a stolen police car) and nearby cars within ~100 px disappeared together with their collisions. The previous car is now always preserved, damaged cars finish their wreck animation, and respawns no longer appear on top of existing cars.
- **Interaction prompts.** An opaque dark plate, stroked text and a clearly separated keycap — white text no longer blends into light/dark texture stripes.
- **Radar.** Removed the frosted-glass blur and glossy highlights from the radar itself; the glass treatment stays on the health/hunger status arcs.

### Improved

- **Vehicle physics:** grip, rain/ice, handbrake, drift, collision sliding, realistic traffic speeds and braking, obstacle avoidance, weather grip for all traffic.
- **Wanted, fines & bribes:** violations now issue fines in ₭; press **B** in the city to pay a bribe (400 ₭ × wanted stars + outstanding fines) and clear one star, or pay only the fine. Fines persist in saves.
- **UI research and polish:** six reports (`docs/ui_research_*.md`) covering GTA V/VI, RDR1/2, Mafia III and Mafia: The Old Country. Added a compact objective chip with distance, unified map marker glyphs and a legend, shared menu palette helpers, and six-language labels.
- **Navigation keys:** `K` opens the quick-locations menu, `J` toggles the journal. Both are rebindable in Settings → Controls and work with any keyboard layout (letters are matched by physical key position).

### Checks

- `py_compile` — OK; `python3 -m unittest discover -s tests -q` — **279/279 OK**. Manual smoke/playtest recommended: car hijacking, rain/drift, bribes, prompts over different textures, map markers/legend.

> Note: the `v0.9.0-alpha.4` tag was previously corrected to commit `85c61df`; Alpha 5 and Alpha 6 are separate releases.

## Pre-release 0.9.0 Alpha 5

- **Music only in the main menu:** in-game radio and gun shop music playback is now disabled — no music or radio plays during gameplay or transitions, while the main menu theme remains unchanged.
- **12-step guided tutorial:** the open-world tutorial was rebuilt into 12 steps (EN/UA/RU/ES/DE/FR) covering movement/HUD, home & interactions, sleep/save and hunger/fridge, phone & map (GPS shortcuts, `G`/`H`), garage/car/trunk, driving, theft & repair, gun shop & ammo, weapons/wheel/firing/reload/knife, nightstand, economy/wanted level, and completion. Progress hooks were added for all core actions; the map is available with `Tab`, `N` skips a step, `Esc` opens the menu, and `Enter` finishes the final step. Control hints were corrected (`H` headlights, `E` horn while driving).
- **Vehicle trunk access:** the trunk now opens only for the player's main `sport` car and player-stolen `stolen-*` vehicles — other/unowned traffic cars no longer expose a trunk.
- **Glass UI polish:** stronger frosted-glass radar/minimap (blur + tint, specular highlights, inner shadows/curvature, rim) and interactive prompts (translucent panel, sheen, inner outline, accent).
- **Quest/story foundation (no story content yet):** new modules `quests.py`, `story_runtime.py`, `ui_story.py`, `engine_radio.py`, `engine_tutorial.py`, `engine_interactions.py`, `engine_quest_hooks.py`, `engine_ui.py` with integration hooks in `engine.py`/`open_world.py`/`settings_manager.py`, plus docs `docs/quest_system.md`, `docs/gta_ui_research.md`, `docs/ui_best_practices_atof.md`.
- **Tests & hygiene:** added `tests/test_quests.py`, expanded settings tests, relaxed survival-radio tests to the new policy; **150 tests passing**.

## Pre-release 0.9.0 Alpha 4

- **Cross-platform UI font:** bundled **Inter** (SIL OFL 1.1, with `assets/fonts/Inter/OFL.txt`) and switched UI/game font loading to the bundled font files for consistent rendering on Windows, macOS, and Linux (with safe fallback).
- **Weapon wheel / quick selection:** redesigned the weapon wheel with a modern glass/sector look, clearer active selection, center info, and ammo labels while keeping the existing selection algorithm and organization (`wheel_open`, `atan2` sector selection, `wheel_slots`, MMB controls).
- **UI polish:** modernized contextual interaction prompts for better contrast and consistency with the current HUD style.
- **Research:** added `docs/alpha4_ui_research.md` summarizing GTA 5/6 and modern game UI patterns plus font selection/integration guidelines used for Alpha 4.

## Pre-release 0.9.0 Alpha 3

- **Radar/HUD:** redesigned the minimap radar with a modern glass look, improved depth/highlights, and prettier, smoother health and hunger status bars.
- **Map markers:** added quick GPS destination shortcuts on the full-screen map — **G** to mark the gun shop and **H** to mark home — alongside existing click-to-set and clear controls, with visible POI markers and localized hints.
- **Storage UI:** redesigned the car trunk and home nightstand menus into compact, modern in-game panels while keeping the same storage/transfer rules.
- **Economy:** added passive shop income of **+100 ₭ per in-game day**; changed the in-game currency from UAH to **krotiks** (**KRO**, symbol **₭**) across the UI.

## Pre-release 0.9.0 Alpha 2

- **Gun shop:** entering the shop now spawns the player near the interior exit; the interior uses the shop collision map. Added interaction at **X:145, Y:224** (**E**, browse assortment) to buy ammunition for firearms the player already owns (prices depend on weapon type). Added a radar in the Gun Shop and in-store music (*Malt Shop Bop* — Kevin MacLeod, 50% volume, with attribution).
- **Weapon system:** SMG removed from the available arsenal. The player can carry up to **2 firearms and 1 knife**; the weapon wheel now has 4 slots (2 firearm slots, knife, unarmed). Added a knife with melee attack. New games start with one fully loaded Mathew 37 pistol (7 in magazine, 30 in reserve). Save data updated for carried weapons and weapon storage.
- **Home storage:** added a nightstand in the hero's house at **X:208, Y:192** (**E**) with a storage menu (capacity 7). Weapons can be moved between storage and carried inventory with limits (1 one-handed firearm, 1 two-handed firearm, 1 knife carried).
- **Vehicle trunk:** added **E** interaction near the rear of cars to open a compact trunk menu for storing and taking items/weapons.
- **Vehicle handling:** braking behavior adjusted — handbrake and brake have priority over throttle, braking can bring the car to a stop, and reverse can be engaged after stopping.
- **HUD/radar:** added a glass-style visual treatment for radars, removed textual hunger/HP labels from radar rings (kept graphical indicators), and removed the on-screen clock from the main HUD (time remains available in the phone).
- **Controls settings:** added a **Controls / Керування** tab in settings with key rebinding and conflict handling (swapping conflicting bindings).
- **Tutorial:** added a **Tutorial / Навчання** option to the main menu with an interactive step-by-step introduction to core mechanics.
- **Localization:** added/updated translations for new interface elements across supported languages (English, Ukrainian, Russian, Spanish, German, French).
- **Other:** interaction prompt fade behavior and menu transition improvements; gun shop and garage-related fixes and polish.

## Version 0.9.0 Alpha 1 — "Pre-release"

- Smooth fade-in and fade-out for interaction button hints.
- Increased garage interaction radius from 10 to 100 pixels for more reliable parking and access.
- Storing a vehicle in the garage now uses a smooth fade transition (fade out, store vehicle, spawn player near garage, fade in) instead of opening the garage menu.
- Localized garage interface text for all supported languages.
- Fixed a stuck-movement bug after entering/leaving/taking a vehicle in the garage (including when pressing movement and E together).

## Version 0.8.0 — "Full Release"

- Uses the supplied weapon textures in the player's hands.
- Starts new games with a full Mathew 37 magazine and no other ammunition.
- Spawns player projectiles from the visible weapon muzzle.
- Sets hunger to 70% after sleeping, regardless of its previous level.
- Keeps the starter vehicle in the garage until selected with E; pressing E at the garage stores the current vehicle.
- Persists stored vehicles and their classes and upgrades across saves.
- Uses the supplied reduced ammunition texture for pistol, shotgun, and SMG projectiles.
- Keeps Goida G-2 projectiles as plain rounds without the ammunition texture.

## Version 0.8.0 Beta 4 — "Garage, Traffic & Rain"

- Adds a garage at the starting vehicle location, opened with E, with up to five stored vehicles.
- Adds six named engine and wheel upgrade levels with prices and vehicle statistics.
- Adds a weather app to the phone and weapon-wheel sprites from `weapons/`.
- The garage interaction point uses a 100-pixel radius; selecting a vehicle places the player inside it.
- Rain now significantly reduces grip and makes driving harder.
- Keeps the player's previous car visible after taking an NPC vehicle.
- Maintains 22 NPC vehicles and respawns missing traffic every 60 seconds.

## Version 0.8.0 Beta 3 — "Weather, Saves & Packaging"

- Adds localized dynamic weather: clear skies, rain, fog, snow, and black ice.
- December through February use winter weather and reduce vehicle grip during snow and ice.
- Adds a `videos/` folder for ordered startup videos; each video can be skipped independently with Esc.
- Saves the active game state only after sleeping at the bed.
- Stores phone settings alongside saves instead of writing into the application directory.
- Uses the bundled `static.ttf` consistently instead of platform-dependent Arial fallbacks.
- Adds `requirements.txt` and `ATOF.spec` for cross-platform PyInstaller preparation.

## Version 0.8.0 Beta 2 — "Open World Combat & HUD"

- Holding the left mouse button keeps firing at the selected weapon's rate; releasing it or losing window focus stops fire.
- Tracks each firearm's magazine and reserve separately, saves those counts, and updates the ammo HUD as soon as the selected weapon changes.
- Adds a shared gunshot effect for player and police fire; the sound source and CC BY 3.0 license are recorded in `sounds/CREDITS.md`.
- Refines vehicle collision masks to follow the visible rotated car sprites and ignore transparent edges and narrow road dashes.
- Adds a localized house fridge with limited food portions that restore hunger.
- Refines the warm black, orange, and brown HUD layout, keeps the speedometer beside the lower-right radar, and smooths house/city scene transitions.

## Version 0.8.0 Alpha 2 — "Open World Survival & Radio"

- Moved the full open-world session loop from the old chapter module into `engine.run_open_world` and removed the chapter registry and `chapters/ch1.py` runtime.
- Added `open_world.py` as a story-only home for future main missions and side quests; it delegates starting the game to the engine.
- Saves now describe the open-world state directly; older saves with a chapter identifier still load, and that obsolete field is ignored.
- Completely overhauled weapon system with 4 firearm types:
  - **Mathew 37 (Pistol)**: 34 damage, 7-round mag, 49 reserve, 1.0s fire delay, 3.0s reload
  - **Svityaz 111 (Shotgun)**: 120 damage (one-shot kill), 5-round mag, 25 reserve, 2.0s fire delay, 6.0s reload
  - **Goida G-2 (Rifle)**: 20 damage, 50-round drum mag, 150 reserve, 0.3s fire delay, 5.0s reload
  - **WR Mini .45 (SMG)**: 25 damage, 20-round mag, 80 reserve, 0.15s fire delay, 3.5s reload
- Removed melee weapon (knife) - all weapons are now firearms
- Implemented reload blocking: cannot fire while reloading
- Added reload audio synchronization with reload duration
- Set max HP for player and NPCs to 100
- Added weapon-specific reload sounds (pistol_reload.wav, shotgun_reload.wav, rifle_reload.wav, smg_reload.wav)
- Added texture slots for weapon sprites (to be filled with custom textures)
- Updated all translations with new weapon names
- Updated default ammo values to match new weapon stats
- Added six CC0 radio tracks across Asphalt FM, Night Shift 88, and НРК (Народне Радіо); source and license links are listed in `radio/CC0_MUSIC_SOURCES.md`.
- Radio stations behave like live broadcasts: their playlists keep advancing while the receiver is off, and turning them back on seeks to the current track position.
- Added a localized glass-style HUD around the minimap, with a two-thirds radar, a hunger meter, and a health ring.
- Hunger starts at 100 and drops by 5 each in-game hour; sprinting is disabled at 20, starvation drains health, and hunger above 70 slowly restores health.
- Added Left Shift sprinting and cursor-facing for armed movement; weapon aim stays within 45 degrees of the character's facing direction.
- Saved hunger and progress through the current in-game hour so survival effects remain consistent after loading.

## Version 0.8.0 Alpha 1 — "Save System & Open World"

- Added 5-slot save system accessible from pause menu (ESC).
- Moved all save/config/statistics files to ~/.atof directory for cross-platform consistency.
- Removed chapter selection from main menu - game now starts directly in open world mode.
- Added cross-platform font fallback list (Arial, DejaVu Sans, Liberation Sans, etc.) for better compatibility.
- Adjusted handgun barrel offset to the right by 10 pixels.
- Updated version to 0.8.0-alpha.1.

## Version 0.7.0 — "Story Foundations"

- Fixed potential KeyError issues when loading game saves by using .get() with defaults.
- Refactored combat system: moved update_combat logic to engine.update_combat_system().
- Refactored save functions: moved save_session_statistics and save_chapter_game_state to engine.
- Reduced ch1.py from 1087 to 916 lines by moving logic to engine.
- Fixed Ukrainian print statement in main.py (removed hardcoded Ukrainian text).
- Added grass sound support in handle_surface_footsteps.
- Updated version to 0.7.0 final release.

## Version 0.7.0 RC 1 — "Story Foundations"

- Fixed type hints in traffic.py (get_traffic_car_image and get_police_car_image now return Optional[pygame.Surface]).
- Refactored player status UI: health bar now appears above the speedometer position, ammo and wanted status moved to bottom-right corner.
- Updated version to 0.7.0-rc.1.

## Version 0.7.0 Beta 2 — "Story Foundations"

- Increased traffic count from 11 to 18 vehicles.
- Moved HOUSE_SLEEP_SPOT and HOUSE_SLEEP_RADIUS from engine.py to constants.py.
- Refactored menu music loading into load_and_play_menu_music() function.
- Updated version to 0.7.0-beta.2.

## Version 0.7.0 Alpha 2 — “Story Foundations”

- Splits **Play** into **Continue Story** and **Choose Chapter**.
- Adds an engine-owned chapter registry and a chapter picker that shows only each available chapter's number and title.
- Starting a selected chapter begins a fresh run; continuing loads the saved chapter, with older saves defaulting to Chapter 1.

## Version 0.7.0 Beta 1 — “Story Foundations”

- Adds car theft with fleeing drivers, armed police response, a wanted level, and honor/respect consequences.
- Adds player health, ammo, and a mouse-wheel weapon selector for unarmed, pistol, knife, and shotgun.
- Moves weapon inventory, firing, projectile collision, health, wanted status, and reputation primitives into the engine.

## Version 0.7.0 Alpha 1 — “Story Foundations”

- Adds engine-owned frame timing, camera transforms, scene lifecycle, and ordered render layers for reusable chapter runtime.
- Centralizes shared image caching, chapter resource preparation, navigation, and house-player behavior behind the engine API.
- Keeps chapter-one world content and existing save-state identifiers intact while preparing the runtime for future story chapters.

## Version 0.6.2 Release — “Driver Inferno”

- Removes automatic night headlights; headlights now turn on only when manually toggled with **H** while driving.

## Version 0.6.1 Release — “Driver Inferno”

- Replaces normal-based, mass-weighted collision response with a simple speed-scaled bounce.
- Makes collision damage increase with impact speed and prevents rebound from pushing the car into the obstacle.
- Renders two distinct headlight beams after the night tint and clips each beam at collision-mask obstacles.

## Version 0.6.0 RC 1 — “Driver Inferno”

- Restarts the car horn on every press and briefly yields nearby traffic without changing its routes.
- Fixes manual headlight toggling and clips headlight beams at collision-mask obstacles.
- Consolidates chapter resource loading and shared sleep-spot handling in the engine.
- Removes the obsolete root-level `Додай` file.

## Version 0.6.0 Beta 2 — “Driver Inferno”

- Shows control keys in their English/US-layout form in every supported language.
- Fixes PyCharm type warnings in vehicle collision and rebound calculations.

## Version 0.6.0 Beta 1 — “Driver Inferno”

- Cycles the in-car radio through Midnight FM, Freeway Radio, and radio off using **,** (previous) and **.** (next).
- Keeps **V** for pausing/resuming playback; all six supported languages show the same English key labels.

## Version 0.6.0 Alpha 2 — “Driver Inferno”

- Expands the in-car radio to two named stations with four downloaded songs across ambient and road-trip playlists.
- Uses **V** to pause/resume at the same point and **C** to switch stations; each track keeps its own playback position, and playlists advance automatically.
- Translates radio status and controls into all six supported languages.

## Version 0.6.0 Alpha 1 — “Driver Inferno”

- Adds an in-car radio toggle on V, with a bundled looping CC0 track and localized on-screen status in all six supported languages.
- Improves crash response: impact damage and rebound now depend on relative closing speed, contact direction, and vehicle mass.
- Gives existing vehicles distinct handling: the player Tornado is faster and more slippery, regular traffic is slower and heavier, and police cars are faster pursuit vehicles.

## Version 0.5.0 Release — “(NOT) Sad City”

- Keeps the GPS destination marker visible on the minimap edge when the destination is outside the radar view.
- Fixes false vehicle collisions with road markings and accounts for the rotated shapes of cars.
- Moves the indoor spawn and sleep/save point to the bed at house coordinates (147, 156).
- Translates the in-game Video settings tab in all six supported languages.
- Adds the horn on E and manual headlights on H; headlights also turn on automatically at night, and brake lights brighten while braking.
- Shows the current FPS in the F3 debug overlay.
- Includes the Alpha 2 driving, terrain, sleep-save, map, lighting, and personal-record features.

## Previous version: 0.5.0 Beta 2 — “(NOT) Sad City”

- Beta 2 added the minimap, collision, bed-save, in-game Video translation, vehicle lights and horn, and debug FPS fixes.

## Previous version: 0.5.0 Beta 1 — “(NOT) Sad City”

- Restricts sleeping and saving to the house; the sleep prompt is localized in every supported language.
- Saves and restores the indoor player position when continuing from a sleep save.
- Removes the sleep interaction from the city and keeps house entry/exit controls separate from sleeping.
- Keeps gameplay and interface prompts translated into English, Ukrainian, Russian, Spanish, German, and French.

## Previous version: 0.5.0 Alpha 2 — “(NOT) Sad City”

- Adjusts vehicle grip for asphalt, dirt, and grass; wet patches on the map reduce grip and acceleration.
- Adds a spacebar handbrake for tight turns and longer drifts.
- Adds a translated sleep-and-save interaction; sleeping fades the screen, advances the clock by nine in-game hours, and saves the player's and car's state.
- Resumes from the sleep save and smoothly transitions lighting through dawn and dusk.
- Opens the full map centered on the player's current position.
- Tracks personal records for top speed, longest drift, and longest distance without a crash.
- Keeps the staged acceleration and high-speed turn speed loss from Alpha 1.

## Previous version: 0.5.0 Alpha 1

- Strengthens drifting progressively as speed rises.
- Reduces speed during turns only from 100 km/h.
- Tunes acceleration to reach 70 km/h quickly, 90 km/h more gradually, and 120 km/h more slowly.
- Makes the GPS destination marker on the radar larger and easier to distinguish with a dark outline, orange body, and white center.
- Displays GPS distance in meters and kilometers, with map prompts translated in all supported languages.

## Previous version: 0.4.2 — “Taxi Ride”

- Adds an English release title, updated release metadata, and the full 0.4.2 changelog for the public GitHub release.
- Refines the GPS marker: the map keeps only the destination point, removes the distance line, and uses a bright orange point that is easier to see.
- Adds set/clear marker sounds for the destination point and keeps marker actions consistent in both the minimap and the full-screen map.
- Boosts the drift feel on turns: it now starts at 30 km/h instead of 40, produces a stronger slide, and reduces speed during cornering.
- Keeps the settings and translations fully aligned across the supported languages and fixes the remaining UI/marker visual issues in the map screens.

## Previous version: 0.4.1 Release Candidate 1

- Adds a GPS destination marker on the Tab map, live straight-line distance, and controls to move or clear the marker.
- Removes the unused NEAT training script, model, and runtime loader; traffic now follows its built-in routes.
- Fixes PyCharm type warnings in traffic and settings normalization and marks intentional repeated menu patterns.
- Beta 1 fixed crash sounds for every collision and oversized rotated 2107 collision boxes.
- Alpha 2 added high-speed drifting when turning above 40 km/h, with visible tire marks.
- Alpha 1 added a **Settings** app to the in-game phone, with five saved phone colors, and the **Nayra Studio** settings credit.

## Previous tagged version: 0.0.4 — “Talking Beaver!”

This is a major update for ATOF.

- Adds Spanish, German, and French translations for menus, gameplay, phone, settings, and statistics.
- Adds last-session statistics for balance, time, treasures found, money earned, and money spent; the main menu opens them from **Additional Content**.
- Adds a resizable window with selectable display resolutions and a configurable FPS limit in the **Video** settings tab. The title-bar square maximizes the window; the FPS limit does not change the monitor's refresh rate.
- Saves video settings in `config.json` and displays the game version in the window title.

## Previous version: 0.0.3

- Adds separate volume controls for music, NPCs, crashes, buttons, and footsteps, including in the pause menu.
- Saves audio, language, and key settings in `config.json`, validates saved values, and reads the previous music-volume setting.
- Fixes player collision checks at map boundaries and makes game assets load from the project directory.
- Adds translated audio-setting labels and clearer volume controls in English, Ukrainian, and Russian.

## Previous version: 0.0.2

- Adds roaming police traffic with collision-aware patrol and pursuit behavior.
- Loads the supplied traffic brain into traffic and police at runtime; police use it for steering while keeping their own patrol and pursuit behavior. The game does not run training.
- Uses physical letter-key positions for movement and in-game shortcuts on any keyboard layout; arrow keys remain supported.
- Includes English, Ukrainian, and Russian text for the menus, repair prompt, exit confirmation, and phone banking screen.
- Plays a soft sound when navigating menus and a click sound when selecting options.

## Languages

The game includes English, Ukrainian, Russian, Spanish, German, and French text.
The main menu's **Additional Content** page shows statistics from the last session.

## Menu sound credits

- Hover sound: [Minimalist Button Hover Sound Effect by Lesiakower](https://pixabay.com/sound-effects/film-special-effects-minimalist-button-hover-sound-effect-399749/)
- Click sound: [UI Click Soft by SoundShelfStudio](https://pixabay.com/sound-effects/technology-ui-click-soft-512213/)

Both effects were shortened/volume-adjusted and converted for in-game use under the [Pixabay Content License](https://pixabay.com/service/license-summary/).

## Radio music credit

- “Crystal Cave (song18)” by [Cynic Project](https://cynicmusic.com/), downloaded from [OpenGameArt.org](https://opengameart.org/content/crystal-cave-song18). The track is marked [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) by its uploader. It is looped in-game; credit is included in appreciation of the creator.
- “Observing the Star” by yd, downloaded from [OpenGameArt.org](https://opengameart.org/content/another-space-background-track), marked CC0 1.0.
- “Freeway Fumes” and “Detour” by [Zane Little Music](https://zanelittle.com/), downloaded from [OpenGameArt.org](https://opengameart.org/content/freeway-fumes) and [OpenGameArt.org](https://opengameart.org/content/detour), both marked CC0 1.0.

## Gun shop music attribution

- *Malt Shop Bop* — Kevin MacLeod ([incompetech.com](https://incompetech.com/music/royalty-free/index.html?isrc=USUAN1100705)), licensed under [Creative Commons: By Attribution 4.0](https://creativecommons.org/licenses/by/4.0/). Used in the Gun Shop interior.
