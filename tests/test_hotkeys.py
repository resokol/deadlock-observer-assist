import pytest
from observer_assist.hotkeys import HotkeyManager, parse_hotkey


class Backend:
    def __init__(self, fail_on=None):
        self.calls=[]; self.active={}; self.fail_on=fail_on
    def register(self,i,mods,vk):
        self.calls.append((i,mods,vk))
        if i==self.fail_on: return False
        self.active[i]=(mods,vk)
        return True
    def unregister(self,i): self.active.pop(i,None)


def test_registration_uses_no_repeat_and_releases_resources():
    b=Backend(); manager=HotkeyManager(b)
    manager.register({'overlay':'Ctrl+Alt+F9','analysis':'Ctrl+Alt+F10'})
    assert len(b.active)==2
    assert all(mods & 0x4000 for _,mods,_ in b.calls)
    manager.unregister()
    assert b.active=={}


def test_partial_registration_conflict_rolls_back():
    b=Backend(fail_on=2)
    with pytest.raises(ValueError, match='занят'):
        HotkeyManager(b).register({'overlay':'Ctrl+Alt+F9','analysis':'Ctrl+Alt+F10'})
    assert b.active=={}


def test_equivalent_duplicate_hotkeys_rejected_before_registering():
    b=Backend()
    with pytest.raises(ValueError):
        HotkeyManager(b).register({'overlay':'Ctrl+Alt+F9','analysis':'Alt+Ctrl+F9'})
    assert b.active=={}
    with pytest.raises(ValueError): parse_hotkey('1')
