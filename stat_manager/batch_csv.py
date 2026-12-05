"""Local, non-destructive one-file-per-final CSV export."""
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from sqlite3 import Error as SqliteError

from .export_profiles import csv_text, export_side
from .tournament_exports import compact_final_match_table


@dataclass(frozen=True)
class BatchCsvResult:
    saved: int
    skipped: int
    errors: tuple


def export_final_csvs(store, directory, *, tournament_id=None):
    """Export saved finals across all stages; never overwrite an existing file."""
    directory = Path(directory)
    matches = store.matches(tournament_id=tournament_id)
    saved = skipped = 0
    errors = []
    for match in matches:
        mid = str(match['match_id'])
        try:
            if not re.fullmatch(r'[0-9]+', mid):
                raise ValueError('Invalid Match ID')
            day = datetime.fromtimestamp(match['played_at'], store.timezone).strftime('%d.%m.%y')
            path = directory / f'{mid}_{day}.csv'
            if path.exists():
                skipped += 1
                continue
            table = compact_final_match_table(store, mid, 'players', stable=True)
            if not table or not table[1]:
                raise ValueError('No final player data')
            headers, rows = table
            side_index = headers.index('side')
            winner = export_side(match['winning_side'])
            headers = (*headers[:side_index], 'winning_side', *headers[side_index:])
            body = csv_text(headers, [
                [*row[:side_index], winner, export_side(row[side_index]), *row[side_index+1:]]
                for row in rows
            ]).encode('utf-8-sig')
            # Exclusive creation also protects against another export writing
            # the same filename between the existence check and this open.
            try:
                file = path.open('xb')
            except FileExistsError:
                skipped += 1
                continue
            try:
                with file:
                    file.write(body)
            except OSError:
                path.unlink(missing_ok=True)
                raise
            saved += 1
        except (OSError, ValueError, OverflowError, TypeError, SqliteError) as error:
            errors.append((mid, str(error)))
    return BatchCsvResult(saved, skipped, tuple(errors))
