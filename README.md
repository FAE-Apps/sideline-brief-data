# Sideline Brief data

Daily briefings for all 32 NFL teams, read by the Sideline Brief iOS app.

- Served by GitHub Pages: `https://fae-apps.github.io/sideline-brief-data/v1/teams/NFL/<ABBR>/briefing.json` (e.g. `NO`, `LAR`).
- Built by `build.py` (Python standard library only) every 3 hours on a free Linux GitHub Actions runner. Files are committed only when something changed.
- Format: the `TeamBriefing` JSON the app decodes (`TeamDaily/Models/TeamBriefing.swift` in FAE-Apps/team-daily).

## Sources (all free)

- Schedules, scores, betting lines, injuries, team and player stats: [nflverse](https://github.com/nflverse/nflverse-data), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Credited in every file's `sources`.
- Team News: headline and link from each team's public site feed. No article text is copied.
- Standings, records, streaks and ranks are computed from the nflverse scores.

No NFL.com data and no paid or AI services are used.

## Run locally

```sh
python3 build.py                 # downloads from nflverse
SKIP_NEWS=1 python3 build.py     # skip the team news feeds
```
