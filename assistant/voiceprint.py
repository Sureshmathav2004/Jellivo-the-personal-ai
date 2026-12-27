"""Turns a piece of speech into 192 numbers that say who is speaking. The words can't be got back from them.

The numbers in voiceprint.npz are those of CAM++ (3D-Speaker, Alibaba, Apache 2.0, "speech_campplus_sv_zh_en_16k-common_advanced"),
which learned from about 200,000 people. This computes the same with numpy alone: the usual program for it needs 60 MB more.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # as in ownvoice.py, before numpy is there

import numpy as np  # noqa: E402

RATE = 16000
FRAME, STEP, FFT, BANDS = 400, 160, 512, 80
BLOCKS = (12, 1), (24, 2), (16, 2)  # how many layers, and how far apart the moments are that each looks at
PART = 100  # moments that share one summary


def _bands() -> np.ndarray:
    mel = lambda hz: 1127 * np.log(1 + hz / 700)
    edge, at = np.linspace(mel(20), mel(RATE / 2), BANDS + 2), mel(np.arange(FFT // 2) * RATE / FFT)[:, None]
    up, down = (at - edge[:-2]) / (edge[1:-1] - edge[:-2]), (edge[2:] - at) / (edge[2:] - edge[1:-1])
    return np.maximum(0, np.minimum(up, down)).astype(np.float32)


BAND = _bands()
WINDOW = ((0.5 - 0.5 * np.cos(2 * np.pi * np.arange(FRAME) / (FRAME - 1))) ** 0.85).astype(np.float32)


def spectrum(sound: np.ndarray) -> np.ndarray:
    """How loud each of 80 bands is, every 10 ms. sound: from -1 to 1."""
    x = np.lib.stride_tricks.sliding_window_view(sound.astype(np.float32), FRAME)[::STEP].copy()
    x -= x.mean(1, keepdims=True)
    x[:, 1:] -= 0.97 * x[:, :-1].copy()
    x[:, 0] *= 0.03
    power = np.abs(np.fft.rfft(x * WINDOW, FFT))[:, :FFT // 2].astype(np.float32) ** 2
    loud = np.log(np.maximum(power @ BAND, np.finfo(np.float32).eps))
    return loud - loud.mean(0)


def relu(x: np.ndarray) -> np.ndarray:
    return np.maximum(x, 0, out=x)


class Voiceprint:
    def __init__(self, path: Path = Path(__file__).with_name("voiceprint.npz")):
        with np.load(path) as file:
            self.numbers = [file[f"arr_{i}"] for i in range(len(file.files) - 1)]  # half precision, in the order in which they are used
            self.crowd = file["crowd"].astype(np.float32)  # 400 strangers, from Google's Speech Commands (CC BY 4.0)

    def of(self, sound: np.ndarray) -> np.ndarray:
        """At least half a second of speech."""
        if len(sound) < RATE // 2:
            sound = np.tile(sound, -(-RATE // 2 // len(sound)))
        self._next = iter(self.numbers)
        x = relu(self._conv(spectrum(sound).T[:, :, None]))
        for step in (2, 1, 2, 1):
            x = self._pair(x, step)
        x = relu(self._conv(x, 2)).transpose(1, 2, 0)
        x = relu(self._dense(self._around(x.reshape(len(x), -1), 5)[::2]))
        for layers, far in BLOCKS:
            for _ in range(layers):
                x = np.concatenate([x, self._layer(x, far)], 1)
            x = self._dense(self._norm(x))
        relu(x)
        x = self._dense(np.concatenate([x.mean(0), x.std(0, ddof=1)]))
        x = x * self._take() + self._take()
        return x / np.linalg.norm(x)

    def _take(self) -> np.ndarray:
        return next(self._next).astype(np.float32)

    def _dense(self, x: np.ndarray) -> np.ndarray:
        x = x @ self._take()
        return np.add(x, self._take(), out=x)

    def _norm(self, x: np.ndarray) -> np.ndarray:
        x = x * self._take()
        return relu(np.add(x, self._take(), out=x))

    def _conv(self, x: np.ndarray, step: int = 1) -> np.ndarray:
        """Bands, moments, channels: each point with its eight neighbours."""
        weights, plus = self._take(), self._take()
        bands, moments, channels = x.shape
        edged = np.zeros((bands + 2, moments + 2, channels), np.float32)
        edged[1:-1, 1:-1] = x
        out = np.empty((-(-bands // step), moments, weights.shape[1]), np.float32)
        for i in range(0, len(out), 4):  # a few bands at a time, to stay small
            rows = np.arange(i, min(i + 4, len(out))) * step
            out[i:i + 4] = np.concatenate([edged[rows + a, b:b + moments] for a in range(3) for b in range(3)], 2) @ weights
        return np.add(out, plus, out=out)

    def _pair(self, x: np.ndarray, step: int) -> np.ndarray:
        y = self._conv(relu(self._conv(x, step)))
        return relu(np.add(y, self._dense(x[::step]) if step > 1 else x, out=y))

    def _around(self, x: np.ndarray, many: int, far: int = 1) -> np.ndarray:
        """Each moment together with those before and after it."""
        edge = many // 2 * far
        edged = np.zeros((len(x) + 2 * edge, x.shape[1]), np.float32)
        edged[edge:edge + len(x)] = x
        return np.concatenate([edged[i * far:i * far + len(x)] for i in range(many)], 1)

    def _layer(self, x: np.ndarray, far: int) -> np.ndarray:
        x = relu(self._dense(self._norm(x)))
        parts = np.stack([x[i:i + PART].mean(0) for i in range(0, len(x), PART)]) + x.mean(0)
        x = self._dense(self._around(x, 3, far))
        weigh = 1 / (1 + np.exp(-self._dense(relu(self._dense(parts)))))
        return x * np.repeat(weigh, PART, 0)[:len(x)]
