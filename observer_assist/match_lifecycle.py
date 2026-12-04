"""Evidence shared by HUD and DSM for narrowly repairing legacy false finals."""
import re

VERIFIED_END = 'native-visible-match-end'
BOUND_END = 'native-lifecycle-v2'
OFFICIAL_END = 'official-match-metadata'


def bound_final(snapshot):
    return ((snapshot.get('finalEvidence') == VERIFIED_END and
             snapshot.get('matchBinding') in (BOUND_END,OFFICIAL_END)) or
            (snapshot.get('finalEvidence') == 'official-completed-match' and
             snapshot.get('matchBinding') == OFFICIAL_END))


def clock_seconds(value):
    match = re.fullmatch(r'(\d{1,4}):([0-5]\d)', str(value))
    return int(match[1])*60+int(match[2]) if match else None


def resumes_legacy_final(previous, current):
    """Only a demonstrably advancing, identified native match may reopen an
    automatic legacy terminal without a winner. Verified/native/Gold operator
    outcomes are immutable; old replay clocks and generic live packets cannot
    retract a true end.
    """
    if not previous or not current or not current.get('matchId') or str(previous.get('matchId')) != str(current['matchId']):
        return False
    strong_old = previous.get('winningSide') is not None or previous.get('finalEvidence')==VERIFIED_END
    if (previous.get('final') is not True and previous.get('matchEnded') is not True or
            bound_final(previous) or strong_old and current.get('matchBinding') != BOUND_END or
            current.get('nativeMatchLive') is not True or current.get('matchEnded') is not False or
            current.get('final') is True or current.get('winningSide') is not None or
            not any(t.get('players') for t in current.get('teams',[]) if isinstance(t,dict))):
        return False
    before = previous.get('durationSeconds')
    if type(before) not in (int,float):
        before=clock_seconds(previous.get('gameClock'))
    after=clock_seconds(current.get('gameClock'))
    if before is None or after is None or after<=before or strong_old and after-before<8:
        return False
    stamp, earlier = current.get('sampledAt'), previous.get('sampledAt')
    return type(stamp) is int and (type(earlier) not in (int,float) or stamp>earlier)
