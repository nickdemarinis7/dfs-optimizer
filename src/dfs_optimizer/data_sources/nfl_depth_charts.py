from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
import json
import re

import requests


NFL_DEPTH_CHART_URL = "https://www.ourlads.com/nfldepthcharts/pfdepthcharts.aspx"
RECEIVER_POSITIONS = {"LWR", "RWR", "SWR"}


@dataclass(frozen=True, slots=True)
class NFLDepthChartEntry:
    team: str
    name: str
    position: str
    depth: int
    practice_squad: bool = False


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.row: list[dict[str, object]] | None = None
        self.cell: dict[str, object] | None = None
        self.rows: list[list[dict[str, object]]] = []

    def handle_starttag(self, tag, attrs) -> None:
        tag = tag.casefold()
        if tag == "tr":
            self.row = []
        elif tag in {"td", "th"} and self.row is not None:
            self.cell = {"text": [], "href": None}
        elif tag == "a" and self.cell is not None:
            self.cell["href"] = dict(attrs).get("href")

    def handle_data(self, data) -> None:
        if self.cell is not None:
            self.cell["text"].append(data)

    def handle_endtag(self, tag) -> None:
        tag = tag.casefold()
        if tag in {"td", "th"} and self.cell is not None:
            self.cell["text"] = " ".join("".join(self.cell["text"]).split())
            self.row.append(self.cell)
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if self.row:
                self.rows.append(self.row)
            self.row = None


def load_nfl_receiver_depth_charts(
    teams: frozenset[str] | set[str] | tuple[str, ...],
    cache_dir: str | Path,
    *,
    refresh: bool = False,
    max_age_hours: float = 6,
    timeout: float = 20,
) -> tuple[NFLDepthChartEntry, ...]:
    """Load Ourlads LWR/RWR/SWR roles with a bounded local cache."""
    requested = frozenset(team.upper() for team in teams)
    # v2 includes explicit practice-squad rows. Do not reuse a fresh-looking
    # v1 receiver-only cache because that would silently restore the exact
    # roster-status gap this source is meant to close.
    path = Path(cache_dir) / "ourlads_nfl_depth_v2.json"
    if not refresh and path.exists():
        age_hours = (
            datetime.now(timezone.utc).timestamp() - path.stat().st_mtime
        ) / 3600
        if age_hours <= max_age_hours:
            cached = json.loads(path.read_text(encoding="utf-8"))
            return tuple(
                NFLDepthChartEntry(**item)
                for item in cached.get("entries", ())
                if item.get("team") in requested
            )
    try:
        response = requests.get(
            NFL_DEPTH_CHART_URL,
            headers={"User-Agent": "dfs-optimizer/0.1 depth-chart client"},
            timeout=timeout,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise OSError(f"could not download NFL receiver depth charts: {exc}") from exc
    entries = parse_nfl_receiver_depth_charts(response.text)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "source": NFL_DEPTH_CHART_URL,
        "entries": [asdict(item) for item in entries],
    }, indent=2), encoding="utf-8")
    return tuple(item for item in entries if item.team in requested)


def parse_nfl_receiver_depth_charts(content: str) -> tuple[NFLDepthChartEntry, ...]:
    """Parse receiver roles and explicit practice-squad listings from Ourlads.

    Salary files routinely retain minimum-priced practice-squad players.  The
    old parser read only LWR/RWR/SWR rows, which meant those players could be
    filtered only by statistical heuristics.  Preserve every practice-squad
    skill-player row so the lineup layer has a direct roster-status signal.
    """
    parser = _TableParser()
    parser.feed(content)
    entries: dict[tuple[str, str], NFLDepthChartEntry] = {}
    current_team = ""
    practice_squad_team = ""
    for row in parser.rows:
        values = [str(cell.get("text") or "").strip() for cell in row]
        heading = " ".join(values)
        practice_match = re.search(
            r"Practice Squad\s*-\s*([A-Za-z .'-]+)", heading, re.I
        )
        if practice_match:
            practice_squad_team = _team_from_heading(practice_match.group(1))
            continue
        if len(row) == 1:
            # Reserve/injured, PUP, and the next team's section use the same
            # one-cell heading shape. They are unavailable for other reasons,
            # but they are not members of the practice squad.
            practice_squad_team = ""
            match = re.search(r"Offense\s*-\s*([A-Za-z .'-]+)", heading, re.I)
            if match:
                current_team = _team_from_heading(match.group(1))
            continue
        row_team = values[0].upper() if values else ""
        if (
            practice_squad_team
            and re.fullmatch(r"[A-Z]{2,3}", row_team)
            and row_team != practice_squad_team
        ):
            practice_squad_team = ""
        if (
            practice_squad_team
            and row_team == practice_squad_team
            and len(values) >= 4
        ):
            position = values[1].upper()
            for depth, player_index in enumerate(range(3, len(row), 2), start=1):
                name = _player_name(values[player_index])
                if not name:
                    continue
                key = (row_team, _normalize(name))
                entries[key] = NFLDepthChartEntry(
                    row_team, name, position, depth, practice_squad=True
                )
            continue
        position_index = next(
            (index for index, value in enumerate(values[:2]) if value.upper() in RECEIVER_POSITIONS),
            None,
        )
        if position_index is None:
            match = re.search(r"Offense\s*-\s*([A-Za-z .'-]+)", heading, re.I)
            if match:
                current_team = _team_from_heading(match.group(1))
            continue
        team = values[0].upper() if position_index == 1 else current_team
        position = values[position_index].upper()
        if not re.fullmatch(r"[A-Z]{2,3}", team):
            continue
        for depth, player_index in enumerate(
            range(position_index + 2, len(row), 2), start=1
        ):
            name = _player_name(values[player_index])
            if not name:
                continue
            key = (team, _normalize(name))
            candidate = NFLDepthChartEntry(team, name, position, depth)
            current = entries.get(key)
            if current is None or depth < current.depth:
                entries[key] = candidate
    return tuple(sorted(entries.values(), key=lambda item: (item.team, item.position, item.depth)))


def _player_name(value: str) -> str:
    value = re.split(
        r"\s+(?:\d{2}/\d|T/|U/|P/|W/|CF\d|SF\d|CC/)", value, maxsplit=1,
        flags=re.I,
    )[0].strip()
    if not value:
        return ""
    if "," in value:
        last, first = (part.strip() for part in value.split(",", 1))
        return f"{first} {last}".strip()
    return value


def _normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def _team_from_heading(value: str) -> str:
    # The all-team table includes abbreviations, so headings are only a
    # fallback for single-team fixtures/pages.
    aliases = {
        "arizona cardinals": "ARI", "atlanta falcons": "ATL",
        "baltimore ravens": "BAL", "buffalo bills": "BUF",
        "carolina panthers": "CAR", "chicago bears": "CHI",
        "cincinnati bengals": "CIN", "cleveland browns": "CLE",
        "dallas cowboys": "DAL", "denver broncos": "DEN",
        "detroit lions": "DET", "green bay packers": "GB",
        "houston texans": "HOU", "indianapolis colts": "IND",
        "jacksonville jaguars": "JAX", "kansas city chiefs": "KC",
        "las vegas raiders": "LV", "los angeles chargers": "LAC",
        "los angeles rams": "LAR", "miami dolphins": "MIA",
        "minnesota vikings": "MIN", "new england patriots": "NE",
        "new orleans saints": "NO", "new york giants": "NYG",
        "new york jets": "NYJ", "philadelphia eagles": "PHI",
        "pittsburgh steelers": "PIT", "san francisco 49ers": "SF",
        "seattle seahawks": "SEA", "tampa bay buccaneers": "TB",
        "tennessee titans": "TEN", "washington commanders": "WAS",
    }
    return aliases.get(value.strip().casefold(), "")
