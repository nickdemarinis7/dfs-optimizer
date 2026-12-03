from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import re

import requests

from dfs_optimizer.models import Slate


ESPN_SCOREBOARD_URL = (
    "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
)
ESPN_SUMMARY_URL = (
    "https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary"
)
TEAM_ALIASES = {"JAC": "JAX", "LAR": "LA"}


@dataclass(frozen=True, slots=True)
class NFLFinalStatusReport:
    finalized_teams: frozenset[str]
    inactive_players: tuple[tuple[str, str], ...]


def fetch_nfl_final_status_report(
    slate: Slate,
    *,
    timeout: float = 12,
) -> NFLFinalStatusReport:
    """Fetch final game-day inactives for games represented by the slate.

    ESPN's game summary changes from preliminary injury designations to the
    game-day inactive list roughly 90 minutes before kickoff.  A healthy
    scratch (``Coach's Decision``) is the publication marker; without it, do
    not infer that a questionable player is active.
    """
    gameday = _slate_gameday(slate)
    if gameday is None:
        return NFLFinalStatusReport(frozenset(), ())
    scoreboard = _get_json(
        ESPN_SCOREBOARD_URL,
        params={"dates": gameday.strftime("%Y%m%d")},
        timeout=timeout,
    )
    slate_matchups = {_matchup(value) for value in slate.games}
    finalized_teams: set[str] = set()
    inactive_players: set[tuple[str, str]] = set()
    for event in scoreboard.get("events", ()):
        competition = (event.get("competitions") or [{}])[0]
        competitors = competition.get("competitors") or ()
        teams = {
            TEAM_ALIASES.get(
                str(item.get("team", {}).get("abbreviation") or "").upper(),
                str(item.get("team", {}).get("abbreviation") or "").upper(),
            )
            for item in competitors
        }
        teams.discard("")
        if len(teams) != 2 or not any(
            set(matchup.split("@")) == teams for matchup in slate_matchups
        ):
            continue
        summary = _get_json(
            ESPN_SUMMARY_URL,
            params={"event": event.get("id")},
            timeout=timeout,
        )
        parsed = parse_espn_final_status_summary(summary, teams)
        finalized_teams.update(parsed.finalized_teams)
        inactive_players.update(parsed.inactive_players)
    return NFLFinalStatusReport(
        frozenset(finalized_teams), tuple(sorted(inactive_players))
    )


def parse_espn_final_status_summary(
    payload: dict,
    expected_teams: set[str] | frozenset[str],
) -> NFLFinalStatusReport:
    inactive: set[tuple[str, str]] = set()
    has_healthy_scratch = False
    covered_teams: set[str] = set()
    for group in payload.get("injuries", ()):
        team = TEAM_ALIASES.get(
            str(group.get("team", {}).get("abbreviation") or "").upper(),
            str(group.get("team", {}).get("abbreviation") or "").upper(),
        )
        if team not in expected_teams:
            continue
        covered_teams.add(team)
        for item in group.get("injuries", ()):
            fantasy_status = (
                item.get("details", {}).get("fantasyStatus", {}).get("description")
                or ""
            ).strip().upper()
            status = str(item.get("status") or "").strip().upper()
            if fantasy_status != "INACTIVE" and status not in {"OUT", "INACTIVE"}:
                continue
            name = str(
                item.get("athlete", {}).get("displayName")
                or item.get("athlete", {}).get("fullName")
                or ""
            ).strip()
            if name:
                inactive.add((name, team))
            if (
                str(item.get("details", {}).get("type") or "").strip().casefold()
                == "coach's decision"
            ):
                has_healthy_scratch = True
    if not has_healthy_scratch:
        return NFLFinalStatusReport(frozenset(), ())
    return NFLFinalStatusReport(
        frozenset(covered_teams & set(expected_teams)), tuple(sorted(inactive))
    )


def _slate_gameday(slate: Slate) -> date | None:
    for game in slate.games:
        match = re.search(r"\b(\d{2}/\d{2}/\d{4})\b", game)
        if match:
            return datetime.strptime(match.group(1), "%m/%d/%Y").date()
    match = re.search(
        r"\b(\d{4}) (?:EST|EDT)-(\d{2}) (?:EST|EDT)-(\d{2})\b",
        slate.source_name,
    )
    if match:
        return date(*(int(value) for value in match.groups()))
    return None


def _matchup(value: str) -> str:
    raw = value.strip().upper().split(maxsplit=1)[0]
    if "@" not in raw:
        return raw
    away, home = raw.split("@", 1)
    return f"{TEAM_ALIASES.get(away, away)}@{TEAM_ALIASES.get(home, home)}"


def _get_json(url: str, *, params: dict[str, str], timeout: float) -> dict:
    try:
        response = requests.get(
            url,
            params=params,
            headers={"User-Agent": "dfs-optimizer/0.1 final-status client"},
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        raise OSError(f"could not download final NFL game status: {exc}") from exc
