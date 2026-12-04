"""Bounded startup and lossless rotation of the diagnostic JSONL archive."""
import gzip
import json
import os
from hashlib import sha256
from datetime import datetime, timezone
from uuid import uuid4

DEFAULT_SEGMENT_BYTES = 64 * 1024 * 1024
ARCHIVE_INTERVALS = {"broadcast": 5, "extended": 2, "debug": 0}
TAIL_BYTES = 4 * 1024 * 1024


def recent_snapshots(path, *, max_bytes=TAIL_BYTES):
    """Recover deduplication state, not history; old snapshots remain on disk."""
    previous = {}
    if not path.exists():
        return previous
    with path.open('rb') as archive:
        archive.seek(0, 2)
        offset = max(0, archive.tell() - max_bytes)
        archive.seek(max(0, offset - 1))
        if offset and archive.read(1) != b'\n':
            archive.readline()
        for line in archive:
            try:
                record = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if isinstance(record, dict) and isinstance(record.get('source'), str) and 'data' in record:
                previous[record['source']] = record['data']
    return previous


def append_snapshot(path, kind, data, *, max_bytes=None):
    line = (json.dumps({'source': kind, 'data': data}, ensure_ascii=False,
                       separators=(',', ':')) + '\n').encode('utf-8')
    rotated = None
    if path.exists() and max_bytes and path.stat().st_size + len(line) > max_bytes:
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        closed = path.with_name(f'{path.stem}-{stamp}-{uuid4().hex[:12]}{path.suffix}')
        # Windows rename can fail if an external reader disallows sharing.
        # Never truncate or silently discard the original in that case.
        try:
            path.rename(closed)
            rotated = closed
        except OSError:
            pass
    with path.open('a+b') as archive:
        archive.seek(0, 2)
        if archive.tell():
            archive.seek(-1, 2)
            if archive.read(1) != b'\n':
                archive.write(b'\n')
        archive.write(line)
    return rotated

def compress_segment(path):
    """Publish a verified lossless gzip replacement for a closed segment.

    A failure or interrupted process leaves the original untouched. This
    function is never called on the active snapshots.jsonl.
    """
    target = path.with_suffix(path.suffix + '.gz')
    staging = target.with_name(target.name + '.tmp-' + uuid4().hex)
    digest = sha256()
    try:
        with path.open('rb') as source, staging.open('xb') as raw:
            with gzip.GzipFile(fileobj=raw, mode='wb', compresslevel=1, mtime=0) as output:
                for block in iter(lambda: source.read(1024*1024), b''):
                    digest.update(block)
                    output.write(block)
            raw.flush()
            os.fsync(raw.fileno())
        check = sha256()
        with gzip.open(staging,'rb') as source:
            for block in iter(lambda: source.read(1024*1024), b''):
                check.update(block)
        if digest.digest() != check.digest():
            raise OSError('Archive compression verification failed')
        staging.replace(target)
        path.unlink()
        return target
    finally:
        staging.unlink(missing_ok=True)
