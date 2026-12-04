import gzip
import json


def test_gzip_is_negotiated_and_preserves_every_legacy_field():
    from observer_assist.json_transport import encode_response
    raw = json.dumps({'teamLogos': ['a'*55000], 'players':[{'heroDamage':0}]}).encode()
    assert encode_response(raw, 'application/json', '') == (raw, None)
    assert encode_response(raw, 'application/json', 'gzip;q=0, *;q=1') == (raw, None)
    body, encoding = encode_response(raw, 'application/json', 'br, gzip;q=0.7')
    assert encoding=='gzip' and len(body) < len(raw)/10
    assert gzip.decompress(body)==raw
    assert encode_response(raw, 'image/png', 'gzip') == (raw, None)


def test_preencoded_full_export_matches_field_and_legacy_requests():
    from urllib.request import Request, urlopen
    from stat_manager.network_export import start_export, snapshot_payload
    payload=snapshot_payload({'match':{'heroDamage':0,'teamLogos':['a'*55000]}},[])
    raw=json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode()
    server=start_export('127.0.0.1/8','test-key',lambda:payload,port=0, encoded_snapshot=lambda:raw)
    try:
        with urlopen(Request(server.data_url(),headers={'Accept-Encoding':'gzip'}),timeout=3) as response:
            assert response.headers['Content-Encoding']=='gzip'
            assert gzip.decompress(response.read())==raw
        with urlopen(server.data_url('/sources/match/heroDamage'),timeout=3) as response:
            assert json.load(response)==0
        with urlopen(server.data_url(),timeout=3) as response:
            assert response.read()==raw
    finally:
        server.close()


def test_compact_logo_transport_is_losslessly_roundtripped():
    from observer_assist.json_transport import pack_shared_logos, unpack_shared_logos
    logo={'left':'data:image/png;base64,'+'a'*50000,'right':'data:image/png;base64,'+'b'*5000}
    value={'stats':{'teamLogos':logo,'players':[{'name':'full nick','kills':0}]},
           'overview':{'match':{'teamLogos':logo}},'recap':{'teamLogos':logo}}
    packed=pack_shared_logos(value)
    assert len(json.dumps(packed)) < len(json.dumps(value))/2
    assert unpack_shared_logos(packed)==value
    assert unpack_shared_logos(value)==value
    assert value['stats']['teamLogos']==logo


def test_compact_overlay_http_and_legacy_client_receive_same_content():
    from urllib.request import Request, urlopen
    from observer_assist.match_stats import StatsLanServer, OVERLAYS_ROUTE
    from observer_assist.json_transport import COMPACT_MEDIA, COMPACT_FORMAT
    from stat_manager.stat_manager import get_json
    logos={'2':'data:image/png;base64,'+'x'*55000}
    current={'stats':{'teamLogos':logos,'kills':0}, 'overview':{'match':{'teamLogos':logos}}}
    server=StatsLanServer('127.0.0.1/8','test-key',lambda:{},port=0,overlay_snapshot=lambda:current)
    try:
        url=server.url.replace('/api/v1/stats',OVERLAYS_ROUTE)
        with urlopen(Request(url,headers={'Accept':COMPACT_MEDIA}),timeout=3) as response:
            wire=json.load(response)
        assert wire['format']==COMPACT_FORMAT
        assert get_json(url)==current
        with urlopen(url,timeout=3) as response:
            assert json.load(response)==current
    finally:
        server.close()
