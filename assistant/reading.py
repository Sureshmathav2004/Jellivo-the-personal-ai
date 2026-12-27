"""Reads the words in a picture with the text recognition that is built into Windows. Nothing leaves the laptop."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from PIL import Image

Box = tuple[int, int, int, int]  # left, top, right, bottom
_worker = ThreadPoolExecutor(1, "reader")  # Windows wants this kept off the thread that reads the controls


def read_words(image: Image.Image) -> list[tuple[str, Box]]:
    """Every piece of text and where it is."""
    return [piece for line in _worker.submit(_recognise, image).result(15) for piece in split(line)]


def _recognise(image: Image.Image) -> list[list[tuple[str, Box]]]:
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import Buffer

    engine = OcrEngine.try_create_from_user_profile_languages() or next(
        filter(None, map(OcrEngine.try_create_from_language, OcrEngine.available_recognizer_languages)), None)
    if not engine:
        raise RuntimeError("Windows has no text recognition for your language")
    # Buttons have small letters, and those are read far better at twice the size.
    scale = 2 if max(image.size) * 2 <= OcrEngine.max_image_dimension else 1
    grey = image.convert("L")
    if scale > 1:
        grey = grey.resize((grey.width * scale, grey.height * scale), Image.BICUBIC)
    pixels = grey.tobytes()
    buffer = Buffer(len(pixels))
    buffer.length = len(pixels)
    with memoryview(buffer) as view:
        view[:] = pixels
    bitmap = SoftwareBitmap.create_copy_from_buffer(buffer, BitmapPixelFormat.GRAY8, grey.width, grey.height)
    lines = []
    for line in engine.recognize_async(bitmap).get().lines:
        words = []
        for word in line.words:
            r = word.bounding_rect
            words.append((word.text, tuple(round(v / scale) for v in (r.x, r.y, r.x + r.width, r.y + r.height))))
        lines.append(words)
    return lines


def split(line: list[tuple[str, Box]]) -> list[tuple[str, Box]]:
    """Windows reads a whole menu bar as one line. A gap wider than the letters are high starts a new piece."""
    height = max((box[3] - box[1] for _, box in line), default=0)
    pieces: list[tuple[str, Box]] = []
    for text, (left, top, right, bottom) in line:
        if pieces and left - pieces[-1][1][2] < 0.9 * height:
            before, box = pieces[-1]
            pieces[-1] = (f"{before} {text}", (box[0], min(box[1], top), right, max(box[3], bottom)))
        else:
            pieces.append((text, (left, top, right, bottom)))
    return pieces
