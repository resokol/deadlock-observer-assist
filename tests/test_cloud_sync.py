import json
from dataclasses import replace
from pathlib import Path
from stat_manager.cloud_sync import (
    CloudBinding, CloudSyncEngine, CloudSyncError, SheetsTabWriter, load_bindings,
    service_account_email, spreadsheet_id, supported_dataset)


def keyfile(tmp_path):
    path=tmp_path/'service.json'
    path.write_text(json.dumps({'type':'service_account','client_email':'test@project.iam.gserviceaccount.com',
        'private_key':'test-fixture-not-a-real-key','token_uri':'https://oauth2.googleapis.com/token'}))
    return path


def binding(tmp_path,tab='Results',dataset='report-1-teamresults-all'):
    return CloudBinding.create(dataset,'Results','https://docs.google.com/spreadsheets/d/test-sheet/edit?gid=0',tab,keyfile(tmp_path))


class Response:
    def __init__(self,body,status=200,headers=None):self.body,self.status_code,self.headers=body,status,headers or {}
    def json(self):return self.body


class Session:
    def __init__(self,sheets):self.sheets=sheets;self.calls=[];self.closed=False
    def get(self,url,**kwargs):
        self.calls.append(('get',url,kwargs));return Response({'sheets':[{'properties':s} for s in self.sheets]})
    def post(self,url,**kwargs):
        self.calls.append(('post',url,kwargs));return Response({})
    def close(self):self.closed=True


def test_existing_tab_atomic_replace_preserves_other_tabs_and_removes_stale_rows(tmp_path):
    b=binding(tmp_path)
    fake=Session([{'title':'Results','sheetId':15,'gridProperties':{'rowCount':50,'columnCount':20}},
                  {'title':'Manual','sheetId':6,'gridProperties':{'rowCount':5,'columnCount':5}}])
    writer=SheetsTabWriter(b,fake)
    writer.write(('name','wins'),[('=do not interpret as formula',2)])
    payload=fake.calls[-1][2]['json']['requests']
    assert len(payload)==1
    update=payload[0]['updateCells']
    assert update['range']=={'sheetId':15,'startRowIndex':0,'startColumnIndex':0,'endRowIndex':50,'endColumnIndex':20}
    assert update['fields']=='userEnteredValue'
    assert update['rows'][1]['values'][0]=={'userEnteredValue':{'stringValue':'=do not interpret as formula'}}
    assert update['rows'][1]['values'][1]=={'userEnteredValue':{'numberValue':2}}
    writer.write(('name','wins'),[])
    assert len(fake.calls[-1][2]['json']['requests'][0]['updateCells']['rows'])==1
    writer.close()
    assert fake.closed


def test_create_tab_and_resize_are_atomic(tmp_path):
    b=binding(tmp_path)
    fake=Session([{'title':'Manual','sheetId':1,'gridProperties':{'rowCount':5,'columnCount':5}}])
    SheetsTabWriter(b,fake).write(('name',),[('A',)])
    add,write=fake.calls[-1][2]['json']['requests']
    ident=add['addSheet']['properties']['sheetId']
    assert ident!=1 and add['addSheet']['properties']['title']=='Results'
    assert write['updateCells']['range']['sheetId']==ident
    fake=Session([{'title':'Results','sheetId':2,'gridProperties':{'rowCount':1,'columnCount':1}}])
    SheetsTabWriter(b,fake).write(('name','wins'),[('A',1)])
    resize,write=fake.calls[-1][2]['json']['requests']
    assert resize['updateSheetProperties']['properties']['gridProperties']=={'rowCount':2,'columnCount':2}
    assert write['updateCells']['range']['endRowIndex']==2


def test_engine_pins_dataset_change_only_multi_target_and_quota_pause(tmp_path):
    b=binding(tmp_path);other=binding(tmp_path,'Players','report-1-players-all')
    duplicate=replace(b,id=other.id)
    assert load_bindings([b.to_dict(),duplicate.to_dict()])==(b,)
    now=[100.]
    tables={b.dataset:(('team',),[('A',)]),other.dataset:(('name',),[('P',)])}
    writes=[];fail=[False]
    class Writer:
        def __init__(self,b):self.b=b
        def write(self,h,r):
            if fail[0]:raise CloudSyncError('quota',retry_after=60)
            writes.append((self.b.id,h,r))
        def close(self):pass
    engine=CloudSyncEngine(Writer,clock=lambda:now[0],wall_clock=lambda:now[0]+1000)
    def step():return engine.step((b,other),tables.get)
    assert step()[b.id].state=='synced'
    now[0]+=3;assert step()[other.id].state=='synced'
    assert len(writes)==2
    now[0]+=10;step();now[0]+=3;step()
    assert len(writes)==2
    tables[b.dataset]=(('team',),[('A',),('B',)])
    now[0]+=10;step();assert len(writes)==3 and writes[-1][0]==b.id
    tables[other.dataset]=(('name',),[('R',)])
    fail[0]=True;now[0]+=3;assert step()[other.id].state=='error'
    now[0]+=20;step();assert len(writes)==3
    now[0]+=40;fail[0]=False;step();now[0]+=3;step()
    assert len(writes)==4
    engine.step((replace(b,enabled=False),other),tables.get)
    assert b.id not in engine.status
    engine.close()


def test_invalid_key_uri_and_unsupported_hud_json(tmp_path):
    import pytest
    path=keyfile(tmp_path)
    assert service_account_email(path)=='test@project.iam.gserviceaccount.com'
    data=json.loads(path.read_text());data['token_uri']='https://untrusted.invalid/token';path.write_text(json.dumps(data))
    with pytest.raises(ValueError):service_account_email(path)
    assert not supported_dataset('dsm-overlay-1-all')
    with pytest.raises(ValueError):spreadsheet_id('https://example.invalid/spreadsheets/d/x/edit')


def test_independent_binding_intervals_and_legacy_settings(tmp_path):
    first=replace(binding(tmp_path),interval_seconds=5)
    second=replace(binding(tmp_path,'Players','live-current'),interval_seconds=60)
    legacy=first.to_dict();legacy.pop('interval_seconds')
    assert load_bindings([legacy])[0].interval_seconds==10
    assert load_bindings([first.to_dict(),second.to_dict()])==(first,second)
    assert load_bindings([{**legacy,'interval_seconds':-1}])[0].interval_seconds==10
    now=[100.]
    seen=[];writes=[]
    class Writer:
        def __init__(self,b):self.b=b
        def write(self,h,r):writes.append(self.b.id)
        def close(self):pass
    engine=CloudSyncEngine(Writer,clock=lambda:now[0])
    def table(dataset):
        seen.append((dataset,now[0]))
        return ('name',),[(str(now[0]),)]
    def step(at,bindings=(first,second)):
        now[0]=at
        return engine.step(bindings,table)
    step(100);step(103);step(105);step(110);step(115)
    assert seen==[(first.dataset,100),(second.dataset,103),(first.dataset,105),(first.dataset,110),(first.dataset,115)]
    # Editing a period changes only that target's schedule; no writer reset.
    writer=engine.writers[first.id][1]
    changed=replace(first,interval_seconds=30)
    step(120,(changed,second))
    assert engine.writers[first.id][1] is writer
    assert engine.due[first.id]==145
    step(145,(changed,second));step(163,(changed,second))
    assert seen[-2:]==[(first.dataset,145),(second.dataset,163)]
    # A quota pause remains effective even when the interval is shortened.
    engine.failures[first.id]=1
    engine.due[first.id]=230
    step(170,(replace(first,interval_seconds=5),second))
    assert engine.due[first.id]==230
    engine.close()
