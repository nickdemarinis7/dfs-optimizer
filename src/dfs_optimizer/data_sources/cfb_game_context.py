from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re

import requests

from dfs_optimizer.models import Slate


ESPN_CFB_SCOREBOARD_URL = (
    "https://site.api.espn.com/apis/site/v2/sports/football/"
    "college-football/scoreboard"
)


@dataclass(frozen=True, slots=True)
class CFBGameContext:
    team: str
    opponent: str
    home_away: str | None
    venue: str | None
    indoor: bool | None
    temperature_f: float | None
    wind_mph: float | None
    condition: str | None
    source: str = "ESPN college-football scoreboard"


def infer_cfb_slate_date(slate: Slate) -> str | None:
    """Return the salary slate date as YYYYMMDD when kickoff text includes it."""
    for player in slate.players:
        match = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", player.game)
        if match:
            month, day, year = (int(value) for value in match.groups())
            return datetime(year, month, day).strftime("%Y%m%d")
    return None


def fetch_cfb_game_context(
    slate: Slate, *, timeout: float = 6
) -> tuple[CFBGameContext, ...]:
    slate_date = infer_cfb_slate_date(slate)
    if slate_date is None:
        return ()
    try:
        response = requests.get(
            ESPN_CFB_SCOREBOARD_URL,
            params={"dates": slate_date, "limit": 250},
            headers={"User-Agent": "dfs-optimizer/0.1 college context client"},
            timeout=timeout,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise OSError(f"could not download current CFB game context: {exc}") from exc
    return parse_cfb_game_context(response.json(), slate.teams)


def parse_cfb_game_context(
    payload: dict, slate_teams: frozenset[str]
) -> tuple[CFBGameContext, ...]:
    output = []
    for event in payload.get("events", ()):
        for competition in event.get("competitions", ()):
            competitors = competition.get("competitors", ())
            teams = {
                _team(item.get("team", {}).get("abbreviation")): item
                for item in competitors
                if item.get("team", {}).get("abbreviation")
            }
            if len(teams) != 2:
                continue
            venue = competition.get("venue") or {}
            weather = competition.get("weather") or event.get("weather") or {}
            condition = (
                weather.get("displayValue")
                or weather.get("conditionId")
                or weather.get("condition")
            )
            wind = weather.get("wind") or {}
            wind_mph = _number(
                wind.get("speed") if isinstance(wind, dict) else None
            )
            if wind_mph is None:
                wind_mph = _number(weather.get("windSpeed"))
            temperature = _number(
                weather.get("temperature") or weather.get("highTemperature")
            )
            for team, item in teams.items():
                if team not in slate_teams:
                    continue
                opponent = next(value for value in teams if value != team)
                output.append(CFBGameContext(
                    team=team,
                    opponent=opponent,
                    home_away=item.get("homeAway"),
                    venue=venue.get("fullName"),
                    indoor=venue.get("indoor") if isinstance(
                        venue.get("indoor"), bool
                    ) else None,
                    temperature_f=temperature,
                    wind_mph=wind_mph,
                    condition=str(condition).strip() if condition else None,
                ))
    return tuple(sorted(output, key=lambda item: item.team))


def _team(value: str | None) -> str:
    aliases = {"USC": "USC", "SC": "SCAR", "NCST": "NCST"}
    key = (value or "").strip().upper()
    return aliases.get(key, key)


def _number(value) -> float | None:
    if value in {None, ""}:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        match = re.search(r"-?\d+(?:\.\d+)?", str(value))
        return float(match.group()) if match else None
