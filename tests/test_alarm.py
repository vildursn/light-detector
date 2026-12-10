import threading
import time

from alerts import audio_alarm
from alerts.audio_alarm import AudioAlarm


class Light:
    color = "red"


def test_fallback_without_sounddevice(monkeypatch, capsys):
    monkeypatch.setattr(audio_alarm, "sd", None)
    alarm = AudioAlarm(repeat_interval=0.01)
    alarm.alert(Light())
    time.sleep(0.1)
    alarm.acknowledge()
    assert "\a" in capsys.readouterr().out


def test_repeats_until_acknowledged_without_overlap(monkeypatch):
    monkeypatch.setattr(audio_alarm, "sd", None)
    plays = []
    alarm = AudioAlarm(repeat_interval=0.01)
    monkeypatch.setattr(alarm, "_play", lambda freq: plays.append(threading.current_thread().name))
    alarm.alert(Light())
    alarm.alert(Light())
    time.sleep(0.1)
    assert alarm.active
    assert len(set(plays)) == 1
    assert len(plays) > 1
    alarm.acknowledge()
    time.sleep(0.1)
    assert not alarm.active
    count = len(plays)
    time.sleep(0.05)
    assert len(plays) == count


def test_hint_printed_when_alarm_starts(monkeypatch, capsys):
    monkeypatch.setattr(audio_alarm, "sd", None)
    alarm = AudioAlarm(repeat_interval=0.01, hint="press Enter")
    alarm.alert(Light())
    alarm.acknowledge()
    assert "press Enter" in capsys.readouterr().out
