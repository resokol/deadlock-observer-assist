import numpy as np
from observer_assist.capture import Frame, SourceValidity
from observer_assist.session import AnalysisSession
from observer_assist.state import ControlState
from observer_assist.profile import Profile


class Source:
    def __init__(self): self.calls=0; self.closed=False; self.time=0; self.valid=True
    def grab(self):
        self.calls+=1
        return Frame(np.zeros((20,20,3),np.uint8),self.time,SourceValidity(self.valid,'lost'))
    def close(self): self.closed=True


def test_stop_analysis_stops_capture_processing_and_clears_history():
    state=ControlState(); source=Source(); processed=[]
    session=AnalysisSession(state,Profile(),lambda:source,
                            detector=lambda *_:processed.append(1) or [])
    session.tick(0)
    assert source.calls==0
    state.toggle_analysis(); session.tick(0)
    assert source.calls==1 and len(processed)==1
    state.toggle_overlay(); source.time=.1; session.tick(.1)
    assert source.calls==2
    state.toggle_analysis(); session.tick(.2); session.tick(.3)
    assert source.closed and source.calls==2 and len(processed)==2
    assert state.result==[] and session.tracker.update([], .3)==[]


def test_delayed_processing_cannot_restore_results_after_stop_restart():
    state=ControlState(); source=Source()
    def detector(*_):
        state.toggle_analysis(); state.toggle_analysis()
        return []
    session=AnalysisSession(state,Profile(),lambda:source,detector=detector)
    state.toggle_analysis(); epoch=state.epoch; session.tick(0)
    assert state.epoch!=epoch and state.result==[]


def test_old_or_invalid_frame_suppresses_predictions():
    for valid,now in [(False,0),(True,2)]:
        state=ControlState();source=Source();source.valid=valid
        session=AnalysisSession(state,Profile(),lambda:source,detector=lambda *_: (_ for _ in ()).throw(AssertionError('must not detect')))
        state.toggle_analysis();session.tick(now)
        assert state.result==[] and session.status!='Анализ работает'


def test_source_error_clears_results_instead_of_killing_session():
    state=ControlState()
    def broken(): raise OSError('capture failed')
    session=AnalysisSession(state,Profile(),broken)
    state.toggle_analysis();session.tick(0)
    assert state.result==[] and 'capture failed' in session.status


def test_capture_time_is_checked_against_clock_after_grab():
    state=ControlState();source=Source();source.time=.2
    session=AnalysisSession(state,Profile(),lambda:source,detector=lambda *_:[],clock=lambda:.21)
    state.toggle_analysis();session.tick(0)
    assert session.status=='Анализ работает'


def test_slow_processing_never_publishes_expired_frame():
    state=ControlState();source=Source();clock=[0]
    def slow(*_):clock[0]=2;return []
    session=AnalysisSession(state,Profile(),lambda:source,detector=slow,clock=lambda:clock[0])
    state.toggle_analysis();session.tick(0)
    assert session.last_success is None
    assert 'свежих' in session.status
