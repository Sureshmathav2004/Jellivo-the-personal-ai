"""The first minutes of somebody new, and what can go wrong at the start."""

import asyncio
import json
import os
import sys

import pytest

from assistant.config import Config


@pytest.mark.parametrize("damaged", ['{"port": 8787,', "", "[1, 2]"])
def test_damaged_settings_are_put_aside_and_it_still_starts(tmp_path, damaged):
    (tmp_path / "settings.json").write_text(damaged)
    assert Config(tmp_path)["port"] == 8787
    assert (tmp_path / "settings.damaged.json").read_text() == damaged
    assert json.loads((tmp_path / "settings.json").read_text())["laptop_token"]


@pytest.mark.asyncio
@pytest.mark.parametrize("speaks", ["another web page", "something else"])
async def test_it_says_so_when_another_program_has_its_number(tmp_path, speaks):
    answer = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nhi" if speaks == "another web page" else b"220 hello\r\n"

    async def other(reader, writer):
        writer.write(answer)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(other, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    (tmp_path / "settings.json").write_text(json.dumps({"port": port}))
    code = f"import asyncio, pathlib; from assistant import config, __main__ as m; m.Config = lambda: config.Config(pathlib.Path({str(tmp_path)!r})); m.open_window = print; asyncio.run(m.main())"
    start = await asyncio.create_subprocess_exec(sys.executable, "-c", code, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=os.environ)
    out, errors = await asyncio.wait_for(start.communicate(), 30)
    server.close()
    assert start.returncode and f"already uses the number {port}" in errors.decode() and "http" not in out.decode()


def test_an_agent_that_does_not_exist_is_not_used(tmp_path):
    (tmp_path / "settings.json").write_text('{"mind": "clude"}')
    assert Config(tmp_path)["mind"] == "claude"


def test_holding_com_is_harmless_elsewhere():
    from assistant import steady

    steady.hold()
    steady.tell_crashes()
    steady.hold()
