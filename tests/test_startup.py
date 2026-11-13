import json
import subprocess
import sys
import cv2
import numpy as np
from observer_assist.profile import Profile, Rect, TeamColor


def run(*args):
    return subprocess.run([sys.executable,'-m','observer_assist',*map(str,args)],capture_output=True,text=True)


def test_corrupt_profile_fails_with_message_before_gui(tmp_path):
    p=tmp_path/'broken.json';p.write_text('{bad')
    result=run('--profile',p)
    assert result.returncode==2
    assert 'профил' in result.stderr.lower()
    assert 'Traceback' not in result.stderr


def test_replay_requires_profile_and_existing_decodable_video(tmp_path):
    result=run('--replay',tmp_path/'missing.mp4')
    assert result.returncode==2 and 'profile' in result.stderr
    p=Profile(roi=Rect(0,0,100,100),target_size=(100,100),teams=[TeamColor(1,20),TeamColor(2,100)])
    path=tmp_path/'profile.json';p.save(path)
    result=run('--profile',path,'--replay',tmp_path/'missing.mp4')
    assert result.returncode==2
    assert 'открыть' in result.stderr.lower()


def test_replay_emits_measured_report_without_invented_accuracy(tmp_path):
    p=Profile(roi=Rect(0,0,100,100),target_size=(100,100),teams=[TeamColor(1,20),TeamColor(2,100)])
    path=tmp_path/'profile.json';p.save(path)
    video=tmp_path/'scene.avi'
    writer=cv2.VideoWriter(str(video),cv2.VideoWriter_fourcc(*'MJPG'),15,(100,100))
    assert writer.isOpened()
    for i in range(24):
        hsv=np.zeros((100,100,3),np.uint8)
        cv2.circle(hsv,(44,50),4,(20,255,255),-1)
        cv2.circle(hsv,(55,50),4,(100,255,255),-1)
        writer.write(cv2.cvtColor(hsv,cv2.COLOR_HSV2BGR))
    writer.release()
    report=tmp_path/'report.json'
    result=run('--profile',path,'--replay',video,'--report',report)
    assert result.returncode==0, result.stderr
    data=json.loads(report.read_text())
    assert data['frames_analyzed']>10
    assert data['events'] and data['events'][0]['kind']=='CONTACT'
    assert 'accuracy' not in data and data['limitations']
