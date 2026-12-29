"""Does a voice of Windows still answer after another thread has finished with COM? Silent. Each try runs in a program of its own, as one of them may crash.
python -m accuracy.steady"""

import subprocess
import sys


def child(held: bool) -> None:
    import ctypes
    import threading

    ctypes.windll.kernel32.SetErrorMode(0x8003)  # no window about a crash
    sys.coinit_flags = 0
    import comtypes

    from assistant.steady import hold, tell_crashes

    tell_crashes()
    comtypes.CoUninitialize()  # its import has begun it on this thread
    if held:
        hold()

    def ask() -> None:
        from winrt.windows.media.speechsynthesis import SpeechSynthesizer

        comtypes.CoInitializeEx(0)
        print("voices:", len(list(SpeechSynthesizer.all_voices)), flush=True)
        comtypes.CoUninitialize()

    for _ in range(4):
        one = threading.Thread(target=ask)
        one.start()
        one.join()
    print("still here", flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        child(sys.argv[1] == "held")
        sys.exit()
    fine = {}
    for how in ("held", "loose"):
        done = subprocess.run([sys.executable, "-m", "accuracy.steady", how], capture_output=True, text=True, timeout=60)
        fine[how] = "still here" in done.stdout
        print(f"{how}: {'works' if fine[how] else 'crashed'}, exit code {done.returncode & 0xFFFFFFFF:#x}, {done.stdout.count('voices:')} of 4 answers")
        if not fine[how]:
            print("  " + "\n  ".join(done.stderr.splitlines()[:6]))
    print("RIGHT" if fine["held"] else "WRONG")
