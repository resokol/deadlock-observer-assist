"""Opt-in operator controls and local camera confirmation loop."""
from time import monotonic, time_ns
from uuid import uuid4
from .hud_switch import HudElementSwitch
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGroupBox,QHBoxLayout,QLabel,QSpinBox,QVBoxLayout
from .auto_director import AutoDirector, live, aligned_relay
from .director_input import WindowsCameraInput
from .director_coordination import Standby
from .i18n_qt import ui_text


STATUS={
    'waiting':'Автокамера: жду свежие данные наблюдателя.',
    'quiet':'Автокамера: сохраняю текущий ракурс.',
    'roster':'Автокамера: жду подтверждённого наблюдаемого игрока и его слот.',
    'hold':'Автокамера: удерживаю кадр.',
    'manual':'Автокамера: ручное управление (15 с).',
    'failed':'Автокамера: игра не подтвердила переключение. Выключите и включите режим.',
    'switching':'Автокамера: жду подтверждение камеры.',
    'active':'Автокамера: найдено интересное событие.',
    'sync':'Автокамера: жду координацию Main.',
    'occupied':'Автокамера: событие уже снимает другой наблюдатель.',
    'focus':'Автокамера: окно игры неактивно или занято управление.',
    'off':'Автокамера выключена.',
    'backup':'Резервный Main: автоуправление при потере связи.',
    'standby':'Резервный Slave: Main подключён.',
}


class DirectorPanel(QGroupBox):
    def __init__(self,settings,sync,parent=None,*,input_factory=WindowsCameraInput):
        super().__init__('Deadlock Observer Assist — авторежиссёр (Panorama)',parent)
        self.sync=sync; self.settings=settings; self.input_factory=input_factory; self.input=None
        self.engine=AutoDirector(); self.client=settings.value("director/client", "", type=str)
        if len(self.client)!=32 or any(c not in "0123456789abcdef" for c in self.client):
            self.client=uuid4().hex; settings.setValue("director/client",self.client)
        self.standby=Standby(self.client)
        self._next=0; self._generation=0; self._latest=None; self._request_at=0
        layout=QVBoxLayout(self)
        self.enabled=HudElementSwitch('Включить авторежиссёр')
        layout.addWidget(self.enabled)
        row=QHBoxLayout(); row.addWidget(QLabel('Минимальная длительность кадра (с)'))
        self.hold=QSpinBox(); self.hold.setRange(3,15); self.hold.setValue(settings.value('director/hold',5,type=int))
        row.addWidget(self.hold); row.addStretch(); layout.addLayout(row)
        self.hold.valueChanged.connect(lambda n:settings.setValue('director/hold',n))
        hint=QLabel('Работает непосредственно по данным Panorama, без скриншотов и калибровки миникарты. Main выбирает главный сюжет, Slave — свободный. '
                    'Ручное переключение приостанавливает авто на 15 с. При потере Main резервный Slave берёт управление, остальные удерживают кадр.')
        hint.setWordWrap(True); layout.addWidget(hint)
        self.source_status=QLabel('Данные Panorama: ожидание')
        self.source_status.setWordWrap(True); layout.addWidget(self.source_status)
        self.status=QLabel(); self.status.setTextFormat(Qt.TextFormat.PlainText); self.status.setWordWrap(True); layout.addWidget(self.status)
        self.enabled.toggled.connect(self._reset)
        self.sync.role_changed.connect(self._role_changed)
        self._status('off')

    def _status(self,key,shot=None):
        text=ui_text(self,STATUS.get(key,STATUS['waiting']))
        if shot: text+=' · '+shot.player.split(':',1)[1]+' · '+ui_text(self,{'fight':'Файт','teamfight':'Командный файт','midboss':'Мидбосс','patron':'Трон','throne':'Финальная фаза трона','idle':'Тихий ракурс'}[shot.reason])
        if self.status.text()!=text: self.status.setText(text)

    def _reset(self,*_):
        self._generation+=1; self.engine.reset(); self.standby.reset(); self._latest=None
        self._status('waiting' if self.enabled.isChecked() else 'off')

    def _role_changed(self,role):
        # A lost/stopped LAN session must never turn a slave into an
        # uncoordinated autonomous observer.
        self.enabled.setChecked(False)
        self._reset()

    def tick(self,frame,history=(),markers=(),ready=False,objectives=()):
        now=monotonic()
        if now<self._next: return
        self._next=now+0.25
        enabled=self.enabled.isChecked()
        role=self.sync.role
        if not enabled and role!='main' and role!='slave': return
        source_text='Данные Panorama: активный наблюдатель' if ready else 'Данные Panorama: ожидание свежего кадра. Если игра запущена без нового сборщика, перезапустите её через менеджер.'
        if self.source_status.text()!=ui_text(self,source_text): self.source_status.setText(ui_text(self,source_text))
        if not ready:
            self.engine.propose(None,now=now)
            self._latest=None
            if enabled: self._status('waiting')
            return
        wall=time_ns()//1_000_000
        relay=next((r for r in reversed(history) if live(frame,wall) and aligned_relay(frame,r,wall)),None)
        current,choices=self.engine.propose(frame,relay,markers,objectives=objectives,now=now,wall=wall,hold=self.hold.value())
        if current is None:
            self._latest=None
            if enabled: self._status(self.engine.status)
            return
        allowed=enabled and self.engine.status in ('active','quiet')
        if allowed:
            try:
                if self.input is None: self.input=self.input_factory()
                if not self.input.foreground():
                    allowed=False; self._status('focus')
                elif self.input.operator_busy():
                    allowed=False; self.engine.manual_until=now+15; self._status('focus')
            except (OSError,RuntimeError): allowed=False; self._status('focus')
        elif enabled: self._status(self.engine.status)
        choices=choices if allowed else []
        # Quiet alternative shots are only offered to a slave whose current
        # viewpoint conflicts with Main or another existing reservation.
        alternatives=[s for s in self.engine.shots if s.player!=current.player and s not in choices] if allowed and role=='slave' else []
        self._latest=(now,frame,current,{s.player:s for s in choices+alternatives})
        if role=='standalone':
            if self.sync.role_selector.currentData()!='standalone':
                if enabled: self._status('sync')
                return
            if choices: self._cut(choices[0])
            elif allowed: self._status(self.engine.status)
            return
        if role=='slave' and enabled and self.standby.takeover(now,self.engine.match):
            self._status('backup')
            free=[s for s in choices if not set(s.group)&self.standby.other_slaves]
            if free: self._cut(free[0])
            # Continue probing Main while acting as the temporary primary.
        if now-self._request_at<0.5: return
        self._request_at=now; generation=self._generation
        request={'client':self.client,'match':self.engine.match,'current':current.wire(),
                 'choices':[s.wire() for s in choices] if not self.engine.pending and not self.standby.active else [],'alternatives':[s.wire() for s in alternatives] if not self.engine.pending and not self.standby.active else [], 'enabled':enabled}
        self.sync.director_claim(request,lambda result:self._answer(generation,request,result))

    def _answer(self,generation,request,result):
        if generation!=self._generation or not self.enabled.isChecked() or self._latest is None: return
        if self.sync.role=='slave':
            was_backup=self.standby.active
            self.standby.receive(result,monotonic(),self.engine.match)
            if was_backup and not self.standby.active:
                # Rejoin as Slave before any new cut. Hold the existing
                # view while Main sees the actual current player.
                self.engine.manual_until=monotonic()+3
                self._status('hold'); return
            if self.standby.active:
                self._status('backup'); return
        now,frame,current,shots=self._latest
        if not isinstance(result,dict) or result.get('match')!=request['match'] or result.get('match')!=self.engine.match:
            self._status('sync'); return
        if result.get('status') in ('waiting-main','full'):
            self._status('sync'); return
        target=result.get('target')
        if (result.get('status')=='granted' and isinstance(target,str) and target in shots and
                current.player==request['current']['target'] and monotonic()-now<0.6 and
                live(frame,time_ns()//1_000_000) and self.engine.pending is None and
                monotonic()>=self.engine.manual_until and not self.engine.failed):
            self._cut(shots[target]); return
        self._status('occupied' if result.get('status')=='occupied' else 'standby' if self.sync.role=='slave' and self.standby.designated else self.engine.status)

    def _cut(self,shot):
        try:
            if self.input is not None and self.input.cut(shot.slot):
                self.engine.requested(shot,now=monotonic()); self._status('switching',shot)
            else:
                self.engine.manual_until=monotonic()+15; self._status('focus')
        except (OSError,RuntimeError):
            self.engine.failed=True; self._status('failed')
