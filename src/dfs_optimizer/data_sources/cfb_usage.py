from __future__ import annotations

from dataclasses import asdict, dataclass
import json

import requests


CFB_PLAYER_USAGE_URL = "https://api.collegefootballdata.com/player/usage"


@dataclass(frozen=True, slots=True)
class CFBPlayerUsage:
    season: int
    player_id: str
    name: str
    position: str
    team: str
    conference: str
    overall: float
    pass_usage: float
    rush_usage: float
    first_down: float
    second_down: float
    third_down: float
    standard_downs: float
    passing_downs: float


def fetch_cfb_player_usage(
    api_key: str,
    season: int,
    *,
    exclude_garbage_time: bool = True,
) -> tuple[CFBPlayerUsage, ...]:
    """Download season-to-date CFBD player usage with bearer authentication."""
    key = api_key.strip()
    if not key:
        raise ValueError("CFBD_API_KEY cannot be empty")
    try:
        response = requests.get(
            CFB_PLAYER_USAGE_URL,
            params={
                "year": int(season),
                "excludeGarbageTime": str(bool(exclude_garbage_time)).lower(),
            },
            headers={"Authorization": f"Bearer {key}"},
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise OSError(f"could not download CFBD player usage: {exc}") from exc
    if not isinstance(payload, list):
        raise OSError("CFBD player usage returned an unexpected response")
    return parse_cfb_player_usage(payload)


def parse_cfb_player_usage(payload: list[dict]) -> tuple[CFBPlayerUsage, ...]:
    output = []
    for row in payload:
        usage = row.get("usage") or {}
        name = str(row.get("name") or "").strip()
        team = str(row.get("team") or "").strip()
        if not name or not team:
            continue
        output.append(CFBPlayerUsage(
            season=_integer(row.get("season")),
            player_id=str(row.get("id") or "").strip(),
            name=name,
            position=str(row.get("position") or "").strip().upper(),
            team=team,
            conference=str(row.get("conference") or "").strip(),
            overall=_number(usage.get("overall")),
            pass_usage=_number(usage.get("pass")),
            rush_usage=_number(usage.get("rush")),
            first_down=_number(usage.get("firstDown")),
            second_down=_number(usage.get("secondDown")),
            third_down=_number(usage.get("thirdDown")),
            standard_downs=_number(usage.get("standardDowns")),
            passing_downs=_number(usage.get("passingDowns")),
        ))
    return tuple(output)


def cfb_player_usage_snapshot(items: tuple[CFBPlayerUsage, ...]) -> bytes:
    """Serialize the exact normalized input used by the projection layer."""
    return json.dumps(
        [asdict(item) for item in items],
        indent=2,
        sort_keys=True,
    ).encode()


def load_cfb_player_usage_snapshot(content: bytes) -> tuple[CFBPlayerUsage, ...]:
    payload = json.loads(content)
    if not isinstance(payload, list):
        raise ValueError("CFB usage snapshot must contain a list")
    return tuple(CFBPlayerUsage(**row) for row in payload)


def _number(value) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, result)


def _integer(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
