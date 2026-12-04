"""One calendar day of confirmed results; HUD-compatible, no DB writes."""
from datetime import date, datetime
import json

from observer_assist.dsm_overlay_history import encode_history, MAX_BYTES
from observer_assist.tournament_analytics import tournament_analytics


def encode_daily_summary(store, tournament_id, day):
    """Date follows the same local start-date filter as DSM history."""
    day = date.fromisoformat(day) if isinstance(day, str) else day
    if type(day) is not date or not tournament_id:
        raise ValueError('Choose a tournament and a valid date.')
    finals = store.matches(tournament_id=tournament_id, start=day, end=day)
    ids = {str(row['match_id']) for row in finals}
    projections = store.tournament_analytics_data(tournament_id, match_ids=ids)
    if not projections:
        raise ValueError('Tournament not found.')
    projection = projections[0]
    document = json.loads(encode_history(projection))
    included = {str(m['id']) for m in document['tournament']['matches']}
    # Keep incomplete team assignment visible instead of losing those finals
    # silently or guessing their identities. The HUD reads only its validated
    # tournament projection and ignores the supplemental operator report.
    document['day'] = day.isoformat()
    document['dateBasis'] = 'match-start-local-time'
    document['receivedMatchCount'] = len(ids)
    document['includedMatchCount'] = len(included)
    document['unassignedMatches'] = [row for row in finals if str(row['match_id']) not in included]
    document['summary'] = tournament_analytics(projection)
    result = json.dumps(document, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
    if len(result) > MAX_BYTES:
        raise ValueError('Daily summary is too large.')
    return result
