from dfs_optimizer.data_sources.nfl_inactives import (
    parse_espn_final_status_summary,
)


def test_parses_final_inactives_after_healthy_scratch_is_published() -> None:
    report = parse_espn_final_status_summary({
        "injuries": [{
            "team": {"abbreviation": "IND"},
            "injuries": [
                {
                    "status": "Out",
                    "athlete": {"displayName": "Riley Leonard"},
                    "details": {
                        "fantasyStatus": {"description": "INACTIVE"},
                        "type": "Coach's Decision",
                    },
                },
                {
                    "status": "Out",
                    "athlete": {"displayName": "Sauce Gardner"},
                    "details": {
                        "fantasyStatus": {"description": "INACTIVE"},
                        "type": "Calf",
                    },
                },
            ],
        }],
    }, {"IND", "HOU"})

    assert report.finalized_teams == frozenset({"IND"})
    assert report.inactive_players == (
        ("Riley Leonard", "IND"), ("Sauce Gardner", "IND")
    )


def test_does_not_treat_preliminary_injury_report_as_final() -> None:
    report = parse_espn_final_status_summary({
        "injuries": [{
            "team": {"abbreviation": "IND"},
            "injuries": [{
                "status": "Questionable",
                "athlete": {"displayName": "Anthony Gould"},
                "details": {"type": "Toe"},
            }],
        }],
    }, {"IND", "HOU"})

    assert report.finalized_teams == frozenset()
    assert report.inactive_players == ()
