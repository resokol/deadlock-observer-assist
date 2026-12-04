import json


def test_archive_reads_only_bounded_recent_complete_frames(tmp_path):
    from stat_manager.snapshot_archive import recent_snapshots
    path = tmp_path / 'snapshots.jsonl'
    path.write_bytes(b'x' * 10000 + b'\n' +
                     b'{"source":"match","data":{"matchId":"123"}}\n' +
                     b'{"source":"heroes","data":{"n":1}}\n' +
                     b'{"source":"heroes","data":{"n":2}}\n' + b'{"source":')
    assert recent_snapshots(path, max_bytes=200) == {
        'match': {'matchId':'123'}, 'heroes': {'n':2}}


def test_archive_rotation_preserves_old_bytes_and_keeps_jsonl_format(tmp_path):
    from stat_manager.snapshot_archive import append_snapshot
    path = tmp_path / 'snapshots.jsonl'
    old = b'{"source":"match","data":{"matchId":"1"}}\n' * 4
    path.write_bytes(old)
    append_snapshot(path, 'match', {'matchId':'2'}, max_bytes=100)
    closed = list(tmp_path.glob('snapshots-*.jsonl'))
    assert len(closed)==1 and closed[0].read_bytes()==old
    assert json.loads(path.read_text()) == {'source':'match','data':{'matchId':'2'}}


def test_closed_archive_is_losslessly_compressed(tmp_path):
    import gzip
    from stat_manager.snapshot_archive import append_snapshot, compress_segment
    path=tmp_path/'snapshots.jsonl'
    old=b'{"source":"match","data":{"heroDamage":0}}\n'*10
    path.write_bytes(old)
    rotated=append_snapshot(path,'match',{'heroDamage':1},max_bytes=100)
    assert rotated is not None
    compressed=compress_segment(rotated)
    assert gzip.decompress(compressed.read_bytes())==old
    assert not rotated.exists()
    assert json.loads(path.read_text())['data']['heroDamage']==1
