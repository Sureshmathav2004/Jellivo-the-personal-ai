"""Your files by name: finding them, and moving, renaming and zipping them. Nothing is ever overwritten, and each of it can be taken back."""

from __future__ import annotations

import asyncio
import errno
import html
import os
import re
import shutil
import time
import zipfile
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from .config import DATA
from .desktop import WINDOWS

FINDS_SECONDS = 4.0  # how long it may look
IN_A_FOLDER = 60  # how many things of one folder are listed
MOST = 8  # files to tell of
MANY = 30  # more than that at once take a tap on Allow
KINDS = {"document": "pdf doc docx odt rtf txt md tex pages", "table": "xlsx xls ods csv", "slides": "pptx ppt odp", "picture": "jpg jpeg png gif webp bmp heic tif tiff svg",
         "video": "mp4 mkv mov avi webm", "sound": "mp3 m4a wav flac ogg", "archive": "zip 7z rar gz tar", "code": "py js ts tsx jsx html css java c cpp cs go rs ipynb sql json"}
FOLDERS = {"desktop": "Desktop", "documents": "Personal", "downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "pictures": "My Pictures", "videos": "My Video", "music": "My Music"}
# Programs' own folders. Nobody looks for their files there, and most files are there.
NOT_YOURS = re.compile(r"[.$~].*|appdata|application data|node_modules|__pycache__|site-packages|windows|program files.*|programdata|perflogs|recovery|system volume information|"
                       r"onedrivetemp|msocache|dist-packages|venv|env|intel|amd|nvidia|\$recycle\.bin", re.I)


@dataclass
class Found:
    path: Path
    fits: float
    changed: float
    size: int
    folder: bool


def places() -> dict[str, Path]:
    """Your own folders. They may have been moved, to OneDrive for example."""
    home, there = Path.home(), {}
    if WINDOWS:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
            for name, value in FOLDERS.items():
                try:
                    there[name] = Path(os.path.expandvars(winreg.QueryValueEx(key, value)[0]))
                except OSError:
                    pass
    return {name: there.get(name, home / name.capitalize()) for name in FOLDERS}


def drives() -> list[Path]:
    """The laptop's own ones, without sticks and other computers."""
    if not WINDOWS:
        return []
    import ctypes

    return [Path(f"{letter}:\\") for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ" if ctypes.windll.kernel32.GetDriveTypeW(f"{letter}:\\") == 3]


def folder_called(name: str) -> Path | None:
    """ "downloads", "my desktop" or a full path."""
    plain = re.sub(r"^(?:the|my)\s+|\s+folder$", "", name.strip().lower())
    if plain in FOLDERS or plain + "s" in FOLDERS:
        return places()[plain if plain in FOLDERS else plain + "s"]
    path = Path(os.path.expandvars(name.strip().strip('"“”'))).expanduser()
    return path if path.is_absolute() else None


def how_well(name: str, words: list[str]) -> float:
    """1 for a name that says just that, 0 for one that doesn't fit."""
    stem = re.sub(r"[_\W]+|(?<=[a-z])(?=[A-Z])|(?<=\D)(?=\d)|(?<=\d)(?=\D)", " ", name).lower().split()
    best = 0.0
    for said in words:
        want = re.sub(r"[_\W]+|(?<=\D)(?=\d)|(?<=\d)(?=\D)", " ", said.lower()).split()
        if not want:
            continue
        hits = 0.0
        for w in want:
            hits += max((1.0 if w == s else 0.8 if len(w) > 3 and s.startswith(w) or len(s) > 3 and w.startswith(s) and len(w) - len(s) < 3 else
                         0.6 if len(w) > 4 and SequenceMatcher(None, w, s).ratio() > 0.8 else 0.0 for s in stem), default=0.0)
        if len(want) > 1 and "".join(want) in "".join(stem):
            hits = len(want)
        if hits / len(want) > 0.55:
            best = max(best, hits / len(want) - 0.02 * max(0, len(stem) - len(want)))
    return max(0.0, best)


def find(words: list[str], kind: str = "", where: Path | None = None, seconds: float = FINDS_SECONDS) -> tuple[list[Found], bool]:
    """The files and folders whose name fits best, the newest of them first. And whether it has looked everywhere.

    Your own folders come first, level by level, so what is likely is found before the time is over.
    """
    ends, end = set(f".{e}" for e in KINDS.get(kind, "").split()), time.monotonic() + seconds
    own = [where] if where else [*dict.fromkeys([*(p for p in places().values() if p.is_dir()), Path.home(), *drives()])]
    seen, found = {os.path.normcase(p) for p in own}, []
    for start in own:
        if words and start in drives() and any(f.fits > 0.85 for f in found):
            break  # it is where files usually are, so there's no need to go through the whole disk
        rows = deque([start])
        while rows:
            if time.monotonic() > end:
                return ranked(found), False
            try:
                entries = list(os.scandir(rows.popleft()))
            except OSError:
                continue
            for entry in entries:
                try:
                    folder = entry.is_dir(follow_symlinks=False)
                    if folder and (NOT_YOURS.fullmatch(entry.name) or entry.is_junction()) or entry.name.startswith((".", "~$")):
                        continue
                    fits = how_well(entry.name if folder else os.path.splitext(entry.name)[0], words) if words else 0.5
                    ending = os.path.splitext(entry.name)[1].lower()
                    if fits and (not kind or kind == "folder" and folder or not folder and ending in ends):
                        told = entry.stat(follow_symlinks=False)
                        if folder or ending not in (".lnk", ".ini", ".tmp", ".crdownload"):
                            found.append(Found(Path(entry.path), fits, told.st_mtime, told.st_size, folder))
                    if folder and os.path.normcase(entry.path) not in seen:
                        rows.append(entry.path)
                except OSError:
                    continue
    return ranked(found), True


def ranked(found: list[Found]) -> list[Found]:
    return sorted(found, key=lambda f: (round(f.fits, 1), f.changed), reverse=True)


def when(at: float) -> str:
    then, now = datetime.fromtimestamp(at), datetime.now()
    days = (now.date() - then.date()).days
    return f"today at {then:%H:%M}" if days == 0 else f"yesterday at {then:%H:%M}" if days == 1 else f"{days} days ago" if 0 < days < 7 else f"{then.day} {then:%B %Y}"


def large(size: int) -> str:
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{size / 1e6:.1f} MB" if size >= 1e6 else f"{max(1, round(size / 1e3))} KB"


# ---- changing them ------------------------------------------------------------------
def may_change(path: Path) -> None:
    """Windows, the programs and whole drives stay as they are."""
    if str(path).startswith(("\\\\", "//")):
        raise PermissionError("that is on another computer")
    if path == Path(path.anchor) or path in (Path.home(), *places().values()):
        raise PermissionError(f"{path} itself has to stay where it is")
    if any(NOT_YOURS.fullmatch(p) and not p.startswith(".") for p in path.parts[1:]):
        raise PermissionError(f"{path} belongs to Windows or to a program. Only files of theirs can be changed")


def free(path: Path) -> Path:
    if os.path.lexists(path):
        raise FileExistsError(f"there is already something called {path.name!r} in {path.parent}, and nothing gets overwritten. Ask them, or use another name")
    return path


def name_for(name: str, path: Path | None = None) -> str:
    """A name that Windows takes. The ending stays, unless the new name has one of its own."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", name).strip().rstrip(". ")
    if not name or re.fullmatch(r"(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", name, re.I):
        raise ValueError(f"{name!r} can't be the name of a file")
    return name + path.suffix if path and path.is_file() and path.suffix and Path(name).suffix.lower() != path.suffix.lower() else name


def move(path: Path, to: Path) -> None:
    """to: where it is afterwards, with its name."""
    free(to)
    used = PermissionError(f"{path.name} is in use, probably open in an app. It has to be closed there first")
    try:
        os.rename(path, to)
    except PermissionError:
        raise used from None
    except OSError as error:
        if error.errno != errno.EXDEV and getattr(error, "winerror", 0) != 17:  # to another drive
            raise
        shutil.copytree(path, to) if path.is_dir() else shutil.copy2(path, to)
        away = path.with_name(f"{path.name}.moved")
        try:
            os.rename(path, away)  # all of it or nothing: if something in it is in use, this fails before anything is gone
        except OSError:
            shutil.rmtree(to) if to.is_dir() else to.unlink()
            raise used from None
        shutil.rmtree(away) if away.is_dir() else away.unlink()


def pack(paths: list[Path], to: Path) -> Path:
    free(to)
    part = to.with_name(to.name + ".part")
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as made:
            for path in paths:
                if path.is_file():
                    made.write(path, path.name)
                    continue
                made.write(path, path.name + "/")
                for inside in sorted(path.rglob("*")):
                    made.write(inside, inside.relative_to(path.parent))
        os.replace(part, to)
    finally:
        part.unlink(missing_ok=True)
    return to


def unpack(path: Path, to: Path) -> Path:
    free(to)
    with zipfile.ZipFile(path) as packed:
        if sum(i.file_size for i in packed.infolist()) > shutil.disk_usage(to.parent).free * 0.8:
            raise OSError("there isn't enough room on the disk for what is in it")
        if any(i.flag_bits & 1 for i in packed.infolist()):
            raise PermissionError("it has a password. They have to open it themselves")
        packed.extractall(to)
    return to


def to_bin(paths: list[Path]) -> None:
    """Into the Recycle Bin, never away for good."""
    if not WINDOWS:
        raise OSError("this needs Windows")
    import ctypes
    from ctypes import wintypes

    class Job(ctypes.Structure):
        _fields_ = [("window", wintypes.HWND), ("what", wintypes.UINT), ("source", wintypes.LPCWSTR), ("target", wintypes.LPCWSTR), ("flags", ctypes.c_ushort),
                    ("stopped", wintypes.BOOL), ("names", ctypes.c_void_p), ("title", wintypes.LPCWSTR)]

    # FO_DELETE. Allow undo, no questions, no window, no message, but do warn before something is gone for good.
    job = Job(None, 3, "\0".join(map(str, paths)) + "\0\0", None, 0x0040 | 0x0010 | 0x0004 | 0x0400 | 0x4000, False, None, None)
    if (trouble := ctypes.windll.shell32.SHFileOperationW(ctypes.byref(job))) or job.stopped:
        raise OSError(f"Windows didn't take it into the Recycle Bin ({trouble:#x}). It may be open in an app")


def in_explorer(window: int) -> tuple[str, list[str], int]:
    """The folder that a File Explorer window shows, what is selected in it, and how many things are there. Runs on the hands thread."""
    import ctypes

    import comtypes.client

    user32 = ctypes.windll.user32
    user32.FindWindowExW.restype, user32.FindWindowExW.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
    title, here = ctypes.create_unicode_buffer(300), []
    front = user32.FindWindowExW(window, None, "ShellTabWindowClass", None)  # the tab that shows
    if front:
        user32.GetWindowTextW(ctypes.c_void_p(front), title, 300)
    shells = comtypes.client.CreateObject("Shell.Application", dynamic=True).Windows()
    for number in range(shells.Count):
        shell = shells.Item(number)
        try:
            if shell and int(shell.HWND) == window:
                here.append(shell)
        except Exception:  # one that is just closing
            continue
    shell = next((s for s in here if s.LocationName == title.value), here[0] if here else None)
    if not shell:
        raise LookupError("that isn't a File Explorer window")
    view = shell.Document
    chosen = view.SelectedItems()
    return view.Folder.Self.Path, [chosen.Item(i).Path for i in range(min(chosen.Count, 200))], view.Folder.Items().Count


def opens(ending: str) -> bool:
    """Whether some app on this laptop opens such files. If none does, Windows would only ask which one to use."""
    if os.name != "nt":
        return True
    import ctypes

    size = ctypes.c_ulong(1000)
    program = ctypes.create_unicode_buffer(size.value)
    failed = ctypes.windll.shlwapi.AssocQueryStringW(0, 2, ending, None, program, ctypes.byref(size))  # 2: the program itself
    return not failed and bool(program.value) and "openwith" not in program.value.lower()


# ---- what Claude can ask for -----------------------------------------------------------
def there(text: str) -> Path:
    path = Path(os.path.expandvars(str(text).strip().strip('"“”'))).expanduser()
    if str(path).startswith(("\\\\", "//")):
        raise PermissionError("that is on another computer")
    if not path.is_absolute():
        raise ValueError(f"give the full path of {text!r}. find_files knows it")
    if not os.path.lexists(path):
        near = sorted((e.name for e in os.scandir(path.parent)), key=lambda n: -SequenceMatcher(None, n.lower(), path.name.lower()).ratio())[:5] if path.parent.is_dir() else []
        raise LookupError(f"{path} doesn't exist" + (f". In that folder there is: {'; '.join(near)}" if near else ""))
    return path


READS = {"pdf", "docx", "pptx", "odt", "odp", "txt", "md", "csv", "tex", "log"}
OWN_DATA = DATA.resolve()
PRIVATE = re.compile(r"passwords?|passcodes?|recovery[ _-]?(?:codes?|keys?|phrase)|seed[ _-]?phrase|backup[ _-]?codes|private[ _-]?keys?|credentials?|secrets?|tokens?", re.I)
AT_ONCE = 16_000  # characters of a document that the AI gets
LARGEST, UNPACKED = 80_000_000, 40_000_000


def may_read(path: Path) -> None:
    path = path.resolve()  # a link may lead anywhere
    if not path.is_file():
        raise ValueError(f"{path.name} is a folder. Give the path of a document")
    if any(NOT_YOURS.fullmatch(p) for p in path.parts[1:]) or path.is_relative_to(OWN_DATA) or PRIVATE.search(path.stem):
        raise PermissionError(f"{path.name} may hold secrets or belongs to a program, so it isn't read. They can open it themselves")
    if path.suffix.lower().lstrip(".") not in READS:
        raise ValueError(f"only {', '.join(sorted(READS))} files can be read this way. Open it with open_file and look at the screen instead")
    if path.stat().st_size > LARGEST:
        raise ValueError("that file is too large to be read this way. Open it with open_file instead")


def words_of(path: Path, enough: int) -> str:
    """What a document says, without its looks. enough: so many characters are needed, and the pages of a long PDF take a while."""
    ending = path.suffix.lower()
    if ending == ".pdf":
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError

        try:
            reader = PdfReader(path)
            if reader.is_encrypted and not reader.decrypt(""):
                raise PermissionError(f"{path.name} is locked with a password. They have to open it themselves")
            pages, length = [], 0
            for n, page in enumerate(reader.pages, 1):
                pages.append(f"[page {n} of {len(reader.pages)}]\n{page.extract_text().strip()}")
                length += len(pages[-1])
                if length > enough:
                    break
            return "\n\n".join(pages)
        except PyPdfError as error:
            raise ValueError(f"{path.name} is damaged or no real PDF ({error})") from None
    if ending in (".docx", ".pptx", ".odt", ".odp"):
        try:
            with zipfile.ZipFile(path) as packed:
                inside = [n for n in packed.namelist() if re.fullmatch(r"word/document\.xml|content\.xml|ppt/slides/slide\d+\.xml", n)]
                if sum(packed.getinfo(n).file_size for n in inside) > UNPACKED:
                    raise ValueError("that file is too large to be read this way. Open it with open_file instead")
                parts = [packed.read(n).decode("utf-8", "replace") for n in sorted(inside, key=lambda n: int((re.findall(r"\d+", n) or [0])[0]))]
        except zipfile.BadZipFile:
            raise ValueError(f"{path.name} is damaged or locked with a password") from None
        lines = re.sub(r"</(?:w:p|a:p|text:p|text:h)>|<(?:w:br|text:line-break)\b[^>]*>", "\n", "\n\n".join(parts))
        return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<(?:w:tab|text:tab)\b[^>]*/>", "\t", lines)))
    data = path.read_bytes()
    return data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace")


class Filing:
    """The part of the tools that looks after files."""

    async def do_read_document(self, path: str, start: int = 0) -> dict:
        file, start = await asyncio.to_thread(there, path), max(0, int(start))
        await asyncio.to_thread(may_read, file)
        text = re.sub(r"\n{3,}", "\n\n", (await asyncio.to_thread(words_of, file, start + AT_ONCE)).strip())
        if not re.sub(r"\[page \d+ of \d+\]|\s", "", text):
            return {"result": "there are no words in it that can be read, only pictures. Open it with open_file and look at the screen"}
        piece = text[start:start + AT_ONCE]
        more = {"go_on_at": start + AT_ONCE} if start + AT_ONCE < len(text) else {}
        return {"result": f"read {file.name}", "words": piece, **more}

    async def do_find_files(self, names: list[str] | None = None, kind: str = "", folder: str = "") -> dict:
        names = [names] if isinstance(names, str) else [n for n in names or [] if n.strip()]
        where = folder_called(folder) if folder else None
        if folder and not where:  # a folder of which only the name is known
            hits, _ = await asyncio.to_thread(find, [folder], "folder")
            if not hits:
                raise LookupError(f"there is no folder called {folder!r}")
            where = hits[0].path
        if where and not where.is_dir():
            raise LookupError(f"{where} doesn't exist")
        if not names and not where:
            raise ValueError("say what it may be called, or in which folder it is")
        found, everywhere = await asyncio.to_thread(find, names, kind, where)
        if not found:
            return {"result": f"nothing with that name{f' in {where}' if where else ''}. " + ("" if everywhere else "I haven't got through all folders yet. ") +
                    "Ask them for another word in its name, or in which folder it may be"}
        best = [f for f in found if f.fits >= found[0].fits - 0.35][:MOST if names else IN_A_FOLDER]  # "sort the files in there" needs every one of them
        if where and not names:
            rest = len(found) - len(best)
            return {"folder": str(where), "found": [{"path": str(f.path), "changed": when(f.changed), **({"folder": True} if f.folder else {})} for f in best],
                    "more": rest, "result": "the newest first. " + (f"{rest} more don't fit in here: ask for one kind or one folder at a time" if rest else "That is all there is in it" if everywhere else "I haven't got through all of it yet")}
        return {"found": [{"path": str(f.path), "changed": when(f.changed), **({"folder": True} if f.folder else {"size": large(f.size)})} for f in best],
                "more": max(0, len(found) - len(best)), "result": "the best and newest first. If it isn't clear which one they mean, ask, with the names and the dates"}

    async def do_selected_files(self) -> dict:
        for handle, _ in await self.hands(self.desktop.windows):
            if self.desktop._program(handle) == "explorer.exe":
                try:
                    folder, chosen, count = await self.hands(in_explorer, handle)
                except LookupError:
                    continue
                return {"folder": folder, "selected": chosen, "things_in_it": count,
                        **({} if chosen else {"result": "nothing is selected. If they said “these”, ask them to select them, or which ones they mean"})}
        raise LookupError("no File Explorer window is open")

    async def do_arrange_files(self, action: str, paths: list[str], to: str = "", name: str = "") -> dict:
        some = [await asyncio.to_thread(there, p) for p in ([paths] if isinstance(paths, str) else paths)]
        if not some and action != "new_folder":
            raise ValueError("say which files, with their full paths")
        for path in some:
            may_change(path)
        self.check()
        if action == "recycle" or len(some) > MANY:
            verb = {"recycle": "Move to the Recycle Bin", "copy": "Copy", "zip": "Zip"}.get(action, "Move")
            await self.approve(f"{verb} {'this' if len(some) == 1 else f'these {len(some)} things'}?", "\n".join(map(str, some[:12])) + ("\n…" if len(some) > 12 else ""))
        if action == "recycle":
            await asyncio.to_thread(to_bin, some)
            self.did(f"moved {', '.join(p.name for p in some[:5])} to the Recycle Bin")
            return {"result": "it's in the Recycle Bin, from where they can take it back"}
        if action == "rename":
            if len(some) != 1:
                raise ValueError("rename one at a time")
            target = some[0].with_name(name_for(name, some[0]))
            if str(target).lower() == str(some[0]).lower():  # only capitals
                os.rename(some[0], target)
            else:
                await asyncio.to_thread(move, some[0], target)
            self.did(f"renamed {some[0].name} to {target.name}", self._simply(f"it’s called {some[0].name} again", _back, [(target, some[0])]))
            return {"result": f"it is called {target.name} now", "path": str(target)}
        if action == "unzip":
            made = [await asyncio.to_thread(unpack, p, (await self._into(to) if to else p.parent) / p.stem) for p in some]
            self.did(f"unpacked {', '.join(p.name for p in some)}", self._simply("the unpacked folder is gone", _remove, made))
            return {"result": "unpacked", "paths": [str(p) for p in made]}
        if action == "zip":
            into = await self._into(to) if to else some[0].parent
            target = into / (re.sub(r"\.zip$", "", name_for(name or (some[0].stem if len(some) == 1 else some[0].parent.name)), flags=re.I) + ".zip")
            await asyncio.to_thread(pack, some, target)
            self.did(f"zipped {len(some)} things into {target.name}", self._simply("the zip file is gone", _remove, [target]))
            return {"result": f"{len(some)} things are in it. The originals are where they were", "path": str(target), "size": large(target.stat().st_size)}
        if action == "new_folder":
            path = Path(os.path.expandvars(to or name)).expanduser() if not (to and name) else (folder_called(to) or Path(to)) / name_for(name)
            if not path.is_absolute():
                raise ValueError("say where, with the full path")
            may_change(path)
            free(path).mkdir()
            self.did(f"made the folder {path}", self._simply(f"the folder {path.name} is gone again", path.rmdir))
            return {"result": "made", "path": str(path)}
        if action not in ("move", "copy"):
            raise ValueError(f"there is no {action!r}")
        new = not (folder_called(to) or Path(to)).exists()
        into = await self._into(to)
        for path in some:
            if into == path.parent and action == "move":
                raise ValueError(f"{path.name} is in {into} already")
            if into == path or path in into.parents:
                raise ValueError(f"{path.name} can't go into itself")
            free(into / path.name)
        done: list[tuple[Path, Path]] = []
        try:
            for path in some:
                self.check()
                await asyncio.to_thread(move if action == "move" else _copy, path, into / path.name)
                done.append((into / path.name, path))
        finally:
            made = [into] if new else []
            if done or made:
                self.did(f"{'moved' if action == 'move' else 'copied'} {', '.join(p.name for _, p in done[:5])}{' and more' if len(done) > 5 else ''} to {into}",
                         self._simply(f"{'it is' if len(done) == 1 else 'they are'} back where {'it was' if len(done) == 1 else 'they were'}", _back, done, made) if action == "move" else
                         self._simply("the copies are gone", _remove, [n for n, _ in done], made))
            if done and len(done) < len(some):
                print("files:", len(done), "of", len(some))
        return {"result": f"{'moved' if action == 'move' else 'copied'} {len(done)} to {into}" + (", which is new" if new else "")}

    async def _into(self, to: str) -> Path:
        """The folder with this name or path. A new one is made, if the one it is in exists."""
        if not to:
            raise ValueError("say to which folder")
        into = folder_called(to)
        if not into:
            raise ValueError(f"give the full path of the folder {to!r}. find_files knows it")
        if into.is_file():
            raise ValueError(f"{into} is a file, not a folder")
        if not into.exists():
            may_change(into)
            if not into.parent.is_dir():
                raise LookupError(f"{into.parent} doesn't exist")
            into.mkdir()
        elif into not in places().values() and into != Path.home() and into != Path(into.anchor):
            may_change(into)
        return into


def _copy(path: Path, to: Path) -> None:
    free(to)
    shutil.copytree(path, to) if path.is_dir() else shutil.copy2(path, to)


def _back(moved: list[tuple[Path, Path]], made: list[Path] = ()) -> bool:
    if any(not os.path.lexists(now) or os.path.lexists(before) and not os.path.samefile(now, before) for now, before in moved):
        raise LookupError("something has changed there since")
    for now, before in moved:
        os.rename(now, before) if str(now).lower() == str(before).lower() else move(now, before)
    return _empty(made)


def _remove(made: list[Path], folders: list[Path] = ()) -> bool:
    """Only what was made here a moment ago, and into the bin even so."""
    if WINDOWS:
        to_bin([p for p in made if p.exists()])
    else:
        for path in made:
            shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)
    return _empty(folders)


def _empty(folders: list[Path]) -> bool:
    for folder in folders:
        try:
            folder.rmdir()
        except OSError:  # something else is in it now
            pass
    return True
