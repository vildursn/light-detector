import threading

import numpy as np

try:
    import sounddevice as sd
except (ImportError, OSError):
    sd = None

_SAMPLE_RATE = 44100
_BEEP_DURATION = 0.15
_BEEP_GAP = 0.08
_BEEPS = 3
_REPEAT_INTERVAL = 2.0

_FREQ = {
    "red": 440,
    "green": 880,
    "white": 660,
}


class AudioAlarm:
    def __init__(self, volume: float = 0.7, repeat_interval: float = _REPEAT_INTERVAL, hint: str | None = None):
        self._hint = hint
        self._volume = volume
        self._repeat_interval = repeat_interval
        self._lock = threading.Lock()
        self._ack = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def active(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def alert(self, light) -> None:
        freq = _FREQ.get(light.color, 660)
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._ack.clear()
            if self._hint:
                print(self._hint)
            self._thread = threading.Thread(target=self._run, args=(freq,), daemon=True)
            self._thread.start()

    def acknowledge(self) -> None:
        self._ack.set()
        if sd is not None:
            sd.stop()

    def _run(self, freq: float) -> None:
        while not self._ack.is_set():
            self._play(freq)
            self._ack.wait(self._repeat_interval)

    def _play(self, freq: float) -> None:
        if sd is None:
            print("\a", end="", flush=True)
            return
        n = int(_SAMPLE_RATE * _BEEP_DURATION)
        gap = np.zeros(int(_SAMPLE_RATE * _BEEP_GAP), dtype=np.float32)
        t = np.linspace(0, _BEEP_DURATION, n, endpoint=False)
        beep = (self._volume * np.sin(2 * np.pi * freq * t)).astype(np.float32)
        signal = np.concatenate([np.concatenate([beep, gap]) for _ in range(_BEEPS)])
        try:
            sd.play(signal, _SAMPLE_RATE)
            sd.wait()
        except Exception as exc:
            print(f"Audio alarm failed: {exc}")
