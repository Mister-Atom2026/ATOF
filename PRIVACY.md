# Privacy Policy — ATOF

**Last updated: 2026-12-11**

ATOF is a local, offline-first game. This policy explains what data is and is not handled.

## What we collect

**Nothing.** ATOF does not collect, transmit, sell, rent or share any personal data. There are no accounts, no analytics, no ads, no telemetry and no tracking pixels.

## Data stored on your device

The following files are created and stored **locally only**, and never leave your machine:

- `config.json` — video/audio settings and input preferences;
- `statistics.json` — play statistics (time played, money, etc.);
- save files under `~/.atof/` (or the platform equivalent);
- `phone_settings.json` — in-game phone preferences.

You can delete these at any time; the game will simply start fresh.

## Update checks

At startup the game may perform a single **anonymous** request to the public GitHub Releases API (`api.github.com`) to check whether a newer version exists. The request contains no identifiers beyond a generic `User-Agent` string; no cookies, tokens, save data or device identifiers are sent. If you are offline, behind a firewall, or the request fails for any reason, the check is silently skipped and the game starts normally. The update check can be ignored freely; it never blocks gameplay.

## Third-party services

- **GitHub Releases** — only the anonymous request described above. See [GitHub's privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement).
- No other network requests are made by the game.

## Children

ATOF is rated **16+**. The game does not knowingly collect any data from anyone, including children, because it collects nothing at all.

## Changes

If this policy changes in a future release, the new version will be bundled with the game and noted in the release notes. Continued use after an update constitutes acceptance of the updated policy.

## Contact

Questions or requests: open an issue at <https://github.com/Mister-Atom2026/ATOF/issues>.
