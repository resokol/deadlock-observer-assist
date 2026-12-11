"""Saved selections for independent, read-only Stat Manager exports."""

from dataclasses import dataclass
from datetime import date
import re

from .tournament_exports import GRAPHICS_SECTIONS, graphics_id


def export_period(period):
    if period.startswith('day-'):
        return None, date.fromisoformat(period[4:])
    if period == 'season-all':
        return None, None
    if period == 'season-unnamed':
        return '', None
    if not period.startswith('season-'):
        raise ValueError('Unknown export period.')
    return bytes.fromhex(period[7:]).decode('utf-8'), None


def export_filters(period, cohort, player):
    season, day = export_period(period)
    return dict(
        season=season, day=day, qualified=cohort == 'qualified',
        advanced_stage=cohort.removeprefix('advanced:') if cohort.startswith('advanced:') else None,
        team_ids=(int(cohort.split(':', 1)[1]),) if cohort.startswith('team:') else (),
        player_ids=(player,) if player != 'all' else (),
    )


@dataclass(frozen=True)
class NamedDataset:
    name: str
    tournament: int
    period: str
    cohort: str
    player: str
    sections: tuple[str, ...]

    @property
    def scope(self):
        return graphics_id(self.tournament, **export_filters(self.period, self.cohort, self.player))


def load_named_datasets(saved):
    datasets = {}
    for key, entry in saved.items():
        if not re.fullmatch(r'[0-9a-f]{32}', key) or not isinstance(entry, dict):
            continue
        try:
            sections = entry['sections']
            if not isinstance(sections, list) or not sections or any(
                    not isinstance(section, str) or section not in GRAPHICS_SECTIONS for section in sections):
                continue
            dataset = NamedDataset(**{**entry, 'sections': tuple(sections)})
            if not isinstance(dataset.name, str) or not 1 <= len(dataset.name.strip()) <= 100:
                continue
            if type(dataset.tournament) is not int or not 0 < dataset.tournament < 10**18:
                continue
            if not all(isinstance(value, str) for value in (dataset.period, dataset.cohort, dataset.player)):
                continue
            if dataset.cohort not in ('all', 'qualified') and not dataset.cohort.startswith(('team:', 'advanced:')):
                continue
            _ = dataset.scope
        except (KeyError, TypeError, ValueError):
            continue
        datasets[key] = dataset
    return datasets
