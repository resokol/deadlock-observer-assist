import argparse
import json
from pathlib import Path
import sys
import os
from time import perf_counter
from .profile import Profile


def analyze_video(path,profile):
    from .events import EventEngine
    from .tracking import Tracker
    from .replay import replay
    tracker,engine=Tracker(),EventEngine()
    events={}
    frames=0
    last=0
    started=perf_counter()
    for now,detections in replay(path,profile):
        frames+=1;last=now
        for e in engine.update(tracker.update(detections,now),now,profile):
            if e.id not in events:
                events[e.id]={'id':e.id,'kind':e.kind,'first_visible':now,'last_visible':now,
                              'x':e.x,'y':e.y,'reason':e.reason}
            events[e.id]['last_visible']=now
    if not frames:
        raise ValueError('В видео нет доступных кадров')
    return {'frames_analyzed':frames,'last_video_time':last,
            'processing_seconds':round(perf_counter()-started,4),'events':list(events.values()),
            'limitations':['Эвристический интерес, не подтверждённый бой.',
                           'Точность и время предупреждения требуют ручной разметки настоящего матча.',
                           'Результаты зависят от калибровки цветов и перекрытий значков.']}


def main(argv=None):
    parser=argparse.ArgumentParser(description='Deadlock Observer Assist — экспериментальный локальный помощник')
    parser.add_argument('--profile',type=Path,help='JSON-профиль калибровки')
    parser.add_argument('--replay',type=Path,help='Проверить видеозапись без запуска GUI')
    parser.add_argument('--report',type=Path,help='Сохранить JSON-отчёт проверки')
    args=parser.parse_args(argv)
    try:
        profile=Profile.load(args.profile) if args.profile else None
        if args.replay:
            if profile is None:
                raise ValueError('Для проверки видео укажите --profile')
            report=analyze_video(args.replay,profile)
            text=json.dumps(report,ensure_ascii=False,indent=2)
            if args.report:
                args.report.parent.mkdir(parents=True,exist_ok=True)
                args.report.write_text(text,encoding='utf-8')
            else:
                print(text)
            return 0
        if args.report:
            raise ValueError('--report используется вместе с --replay')
    except (ValueError,OSError) as exc:
        print(f'Ошибка: {exc}',file=sys.stderr)
        return 2
    from .win32 import set_dpi_awareness
    set_dpi_awareness()
    from PySide6.QtWidgets import QApplication
    app=QApplication(sys.argv[:1])
    panel=create_panel(profile)
    panel.show()
    return app.exec()


def create_panel(profile=None):
    from .win32 import WindowsApi
    from .ui import ControlPanel

    config_root=Path(os.environ.get('LOCALAPPDATA',os.environ.get('XDG_CONFIG_HOME',str(Path.home()/'.config'))))
    config_path=config_root/'DeadlockObserverAssist'/'profile.json'
    saved_error=None
    if profile is None and config_path.is_file():
        try:profile=Profile.load(config_path)
        except ValueError:saved_error='Сохранённая настройка повреждена. Повторите автонастройку.'
    error=None
    try:
        api=WindowsApi()
    except (RuntimeError,OSError,AttributeError) as exc:
        api=None;error=str(exc)
    panel=ControlPanel(api=api,profile=profile,config_path=config_path)
    if error:
        panel.status.setText(error+' Здесь доступны калибровка по файлу и проверка записи.')
    elif saved_error:panel.status.setText(saved_error)
    return panel


if __name__=='__main__':
    raise SystemExit(main())
