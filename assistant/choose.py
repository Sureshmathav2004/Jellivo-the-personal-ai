"""Choose the one phone app that you talk to Jellivo through, and the one agent that does what you say:

    python -m assistant.choose --phone android --agent codex
    python -m assistant.choose --agent other --command "opencode acp"

Without anything, it only says what is chosen. For you, and for an agent that follows the skill jellivo-voice-control."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import urllib.error
import urllib.request

from . import agent
from .config import PHONES, Config


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="choose", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--phone", choices=list(PHONES))
    parser.add_argument("--agent", choices=list(agent.WHO))
    parser.add_argument("--command", help="for --agent other: what starts it. It has to speak the Agent Client Protocol")
    wanted, config = parser.parse_args(), Config()
    command = wanted.command or config["agent_command"]
    if wanted.command and wanted.agent != "other" or wanted.agent == "other" and not command:
        parser.error("--agent other and --command go together")

    url = f"http://127.0.0.1:{config['port']}/choose"
    body = {"token": config["laptop_token"], "phone": wanted.phone, "agent": wanted.agent, "command": command}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, json.dumps(body).encode()), timeout=30) as answer:
            phones = json.load(answer)["phones"]
    except urllib.error.HTTPError as error:
        sys.exit(f"Jellivo didn’t take it ({error.code}). Quit it, start it again, and then try once more.")
    except OSError:  # it isn't running
        phones = None
        config.values.update({"phone_app": wanted.phone or config["phone_app"], "mind": wanted.agent or config["mind"]} | ({"agent_command": command} if wanted.agent == "other" else {}))
        config.save()

    config = Config()  # as it is saved now
    app, mind = PHONES.get(config["phone_app"]), config["mind"]
    print(f"Phone app: {app or 'not chosen yet, so either'}")
    print(f"Agent: {agent.WHO[mind]}{' (' + config['agent_command'] + ')' if mind == 'other' else ''}")
    print("Jellivo isn’t running. It uses these when you start it." if phones is None else "Jellivo is running and uses these now.")
    if trouble := "Gemini needs a free Google key. Paste it in Jellivo’s Settings." if mind == "gemini" and not config.api_key() else asyncio.run(agent.problem(mind, config["agent_command"])):
        print(f"Still to do: {trouble}")
    if app and phones is not None and config["phone_app"] not in phones:
        print(f"Still to do: the {app} app isn’t connected now. Open it on the phone. If it was never paired: double-click “Connect phone”, then scan the code from Jellivo’s Settings.")


if __name__ == "__main__":
    main()
