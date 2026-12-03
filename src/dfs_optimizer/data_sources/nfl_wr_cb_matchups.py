from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
import io
import json
import re

import requests


ESPN_WR_CB_URL = "https://g.espncdn.com/s/ffldraftkit/{yy}/NFL{yy}_CS_WRCB.pdf?adddata={season}CS_WRCB"
TEAM_ALIASES = {
    "ARZ": "ARI", "BLT": "BAL", "CLV": "CLE", "HST": "HOU",
    "JAC": "JAX", "LA": "LAR", "WSH": "WAS",
}


@dataclass(frozen=True, slots=True)
class WRCornerMatchup:
    week: int | None
    receiver_team: str
    receiver: str
    receiver_position: str
    receiver_left_pct: int
    receiver_slot_pct: int
    receiver_right_pct: int
    defense: str
    defender: str
    defender_position: str
    defender_right_pct: int
    defender_slot_pct: int
    defender_left_pct: int
    zone_pct: int | None
    matchup_target_rate_delta: float
    matchup_fantasy_rate_delta: float
    projected_shadow: bool
    source: str = "ESPN WR/CB Matchup Cheatsheet"
    receiver_routes_run: int | None = None
    receiver_targets_per_route: float | None = None


ROW_PATTERN = re.compile(
    r"^(?P<off>[A-Z]{2,3}) (?P<receiver>.+?) (?P<rpos>[LSR]) "
    r"(?P<tgt>\d+)% (?P<rheight>\d-\d{1,2}) (?P<rweight>\d+) "
    r"(?P<rl>\d+)% (?P<rs>\d+)% (?P<rr>\d+)% "
    r"(?P<routes>\d+) (?P<target_rate>\d+)% (?P<fantasy_rate>-?\d+\.\d+) "
    r"(?P<match_target>-?\d+)% (?P<match_fantasy>-?\d+\.\d+) "
    r"(?P<shadow>S )?(?P<def>[A-Z]{2,3}) "
    r"(?:(?P<zone>\d+)% )?"
    r"(?P<defender>.+?) (?P<dpos>[LSR]) "
    r"(?P<dheight>\d-\d{1,2}) (?P<dweight>\d+) "
    r"(?P<dr>\d+)% (?P<ds>\d+)% (?P<dl>\d+)% "
    r"(?P<d_snap_routes>\d+) (?P<d_snap_target>\d+)% (?P<d_snap_fantasy>-?\d+\.\d+) "
    r"(?P<d_cov_routes>\d+) (?P<d_cov_target>\d+)% (?P<d_cov_fantasy>-?\d+\.\d+)$"
)


def load_wr_cb_matchups(
    season: int,
    cache_dir: str | Path,
    *,
    refresh: bool = False,
    max_age_hours: float = 6,
    timeout: float = 25,
) -> tuple[WRCornerMatchup, ...]:
    """Load ESPN's current public WR/CB sheet with a bounded cache."""
    path = Path(cache_dir) / f"espn_wr_cb_matchups_{season}.json"
    if not refresh and path.exists():
        age_hours = (
            datetime.now(timezone.utc).timestamp() - path.stat().st_mtime
        ) / 3600
        if age_hours <= max_age_hours:
            payload = json.loads(path.read_text(encoding="utf-8"))
            return tuple(WRCornerMatchup(**item) for item in payload.get("matchups", ()))
    url = ESPN_WR_CB_URL.format(yy=str(season)[-2:], season=season)
    try:
        response = requests.get(
            url,
            headers={"User-Agent": "dfs-optimizer/0.1 matchup client"},
            timeout=timeout,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise OSError(f"could not download current WR/CB matchups: {exc}") from exc
    matchups = parse_wr_cb_matchups_pdf(response.content)
    if not matchups:
        raise ValueError("current WR/CB matchup sheet did not contain parseable rows")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "url": url,
        "matchups": [asdict(item) for item in matchups],
    }, indent=2), encoding="utf-8")
    return matchups


def parse_wr_cb_matchups_pdf(content: bytes) -> tuple[WRCornerMatchup, ...]:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(content)) as document:
        text = document.pages[0].extract_text(x_tolerance=2, y_tolerance=2) or ""
    return parse_wr_cb_matchups_text(text)


def parse_wr_cb_matchups_text(text: str) -> tuple[WRCornerMatchup, ...]:
    """Parse extracted text; separated for deterministic fixture testing."""
    parsed = []
    week_match = re.search(r"\bWeek\s+(\d+)\b", text, re.I)
    week = int(week_match.group(1)) if week_match else None
    for line in text.splitlines():
        match = ROW_PATTERN.match(line.strip())
        if not match:
            continue
        values = match.groupdict()
        parsed.append(WRCornerMatchup(
            week=week,
            receiver_team=_team(values["off"]),
            receiver=values["receiver"],
            receiver_position=values["rpos"],
            receiver_left_pct=int(values["rl"]),
            receiver_slot_pct=int(values["rs"]),
            receiver_right_pct=int(values["rr"]),
            defense=_team(values["def"]),
            defender=values["defender"],
            defender_position=values["dpos"],
            defender_right_pct=int(values["dr"]),
            defender_slot_pct=int(values["ds"]),
            defender_left_pct=int(values["dl"]),
            zone_pct=int(values["zone"]) if values["zone"] else None,
            matchup_target_rate_delta=int(values["match_target"]) / 100,
            matchup_fantasy_rate_delta=float(values["match_fantasy"]),
            projected_shadow=bool(values["shadow"]),
            receiver_routes_run=int(values["routes"]),
            receiver_targets_per_route=int(values["target_rate"]) / 100,
        ))
    return tuple(parsed)


def _team(value: str) -> str:
    return TEAM_ALIASES.get(value, value)
