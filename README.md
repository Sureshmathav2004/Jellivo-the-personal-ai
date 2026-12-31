# Jellivo: a personal AI that uses your Windows laptop or Mac for you

Talk to your laptop and it does the work. Jellivo hears you, sees the screen, and clicks and types in your real apps:

> "Hey Jellivo, find my CV and move it to a new folder called Jobs."
> "Tell Anna on WhatsApp that I'm ten minutes late."
> "Compare the first three electric cars you find and write a Word report about them."

It runs on your own laptop. The thinking is done by the AI you choose, and anything risky waits until you press **Allow**.

## Which AI can I use?

**To talk to Jellivo**, choose one agent that does what you say:

| Agent | What it can do | What you need |
|---|---|---|
| **Claude** (the default) | The full assistant: voice, screen, big jobs, memory | [Claude Code](https://claude.com/claude-code), signed in with your Claude plan. No API key |
| **Codex** | The same | [Codex CLI](https://developers.openai.com/codex/cli) or the ChatGPT extension for VS Code, signed in with your ChatGPT plan |
| **Gemini** | Voice, screen and longer jobs | A free key from [Google AI Studio](https://aistudio.google.com/apikey) |
| **Another agent** | The same as Claude, if it speaks the [Agent Client Protocol](https://agentclientprotocol.com). Tried with [OpenCode](https://opencode.ai) and Gemini CLI | The command that starts it, such as `opencode acp` or `gemini --acp` |

**To type in your AI's own app instead**, connect it once: [ChatGPT, Claude Code, Gemini CLI or any other AI that speaks MCP](#connect-chatgpt-or-any-other-ai). It then uses Jellivo as its eyes, mouse and keyboard.

## Install

You need Windows 11 or a Mac, [Google Chrome](https://www.google.com/chrome/) and a microphone. Chrome turns your speech into text. Windows 10 may work, but hasn't been tried. **On a Mac, go to [Install on a Mac](#install-on-a-mac).**

1. Get the code: **Code > Download ZIP** on this page and unzip it, or
   `git clone https://github.com/Sureshmathav2004/Jellivo-the-personal-ai.git`
2. Double-click **`Setup.cmd`** once. It installs [uv](https://docs.astral.sh/uv/) if it is missing, and then Python and the packages into this folder.
3. Double-click **`Start.cmd`**. A small window opens. If something is missing, its Settings say what to do.
4. Say **"Hey Jellivo"**, click the jellyfish above the clock, or press **Ctrl + Shift + Space**, and talk.

**To stop it at any moment, press Esc twice**, press Stop, or say "stop". Moving the mouse while Jellivo is using it stops it too.

### Install on a Mac

macOS 13 or newer. This is new: it was tested on GitHub's Macs, where nobody speaks into a microphone, so please [report](https://github.com/Sureshmathav2004/Jellivo-the-personal-ai/issues) what doesn't work.

1. Open **Terminal** and paste this. It puts Jellivo into your home folder and installs what it needs:

   ```
   cd ~ && curl -L https://github.com/Sureshmathav2004/Jellivo-the-personal-ai/archive/refs/heads/main.tar.gz | tar xz && bash Jellivo-the-personal-ai-main/Setup.command
   ```
2. Double-click **`Start.command`** in that folder.
3. macOS asks what Jellivo may do. In **System Settings > Privacy & Security**, switch Jellivo on under **Accessibility** (to click and type), **Screen & System Audio Recording** (to see the screen) and **Input Monitoring** (for the shortcut and Esc). Then quit Jellivo in its Settings and start it again. It asks for the microphone, and for apps such as Finder, when it first needs them.
4. Say **"Hey Jellivo"**, click the jellyfish, or press **Control + Shift + Space**, and talk.

Wherever this page says `.cmd`, use the `.command` file of the same name.

**What is different on a Mac:** notes appear in TextEdit instead of Notepad. Jellivo works in the window in front, not behind yours. Videos don't get quieter while you talk. macOS lets no app make desktops or move windows between them. Drawing in Paint and changing sheets inside the Excel program don't work.

### Or let your AI install it

Paste this into Claude Code, Codex, Cursor or another AI that can run commands on your PC:

```text
Clone https://github.com/Sureshmathav2004/Jellivo-the-personal-ai and read its README.md.
Check that I have Windows 11 or a Mac, Google Chrome and uv, and install what is missing.
Run "uv sync --no-dev" in the folder, or on a Mac "bash Setup.command". Then follow .agents/skills/jellivo-voice-control/SKILL.md
to set up my phone and my agent, and tell me how to start Jellivo.
```

## Choose your phone app and your agent

You talk to Jellivo through one phone app, iPhone or Android, and one agent does what you say. A new choice replaces the old one, and Jellivo keeps both for next time. There are three ways to choose:

- **In Jellivo's Settings:** the agent under "Who thinks and acts", the app under "Phone".
- **Let an AI ask you:** open this folder in Claude Code, Codex, Gemini CLI or another agent and say *"Set up voice control of Jellivo"*. They follow the skill [jellivo-voice-control](.agents/skills/jellivo-voice-control/SKILL.md).
- **In a terminal in this folder:**

  ```
  uv run --no-dev python -m assistant.choose --phone android --agent codex
  uv run --no-dev python -m assistant.choose --agent other --command "opencode acp"
  ```

  Without anything behind it, the command tells you what is chosen and what is still missing.

A phone of the other kind still shows the screen and takes what you type. Codex gets only Jellivo's tools and web search. **Another agent keeps its own tools too**, such as a shell. Jellivo turns down whatever it asks permission for besides Jellivo's tools, but some agents don't ask: OpenCode runs commands without asking unless you change its settings.

## Connect ChatGPT or any other AI

Jellivo offers its tools through [MCP](https://modelcontextprotocol.io), the common way for AIs to use other programs. This is off until you turn it on.

1. Start Jellivo. In Settings, any agent but Gemini has to be chosen. Leave it on Claude if you have none: it needn't be installed for this.
2. Double-click **`Connect another AI.cmd`**. It makes a secret key and prints the exact settings to paste for ChatGPT, Gemini CLI, Claude Code and others.
3. Restart that AI and try: *"Use jellivo to open Notepad and type hello."*

For ChatGPT, the settings go into `%USERPROFILE%\.codex\config.toml`, which the ChatGPT desktop app, Codex CLI and the Codex editor extension share:

```toml
[mcp_servers.jellivo]
url = "http://127.0.0.1:8787/mcp"
http_headers = { "Authorization" = "Bearer YOUR-KEY" }
tool_timeout_sec = 150
```

ChatGPT in the browser can't do this, because it can't reach programs on your laptop.

**What a connected AI can do:** see the screen, click, type, scroll, open apps, pages and files, find, read and arrange files, write Word documents, change the volume, and undo.

**What it can't do:** read what Jellivo remembers about you, run commands through Jellivo, or send your WhatsApp messages through Jellivo's own message tool. Sending, buying and deleting still wait for your **Allow**. After you stop it, nothing goes on until you talk to Jellivo again.

To cut off every connected AI, run `"Connect another AI.cmd" --off` in a terminal in this folder.

## What you can say

| | For example |
|---|---|
| **Everyday commands**, done at once without using your AI plan | "scroll down", "next tab", "open Spotify", "volume 40", "click Sign in", "play the second video", "open Notepad and type hello", "show numbers", then "click 12" |
| **Anything on the screen** | "fill in this form with my details", "sort this list by price" |
| **WhatsApp** | "what's new in WhatsApp?", "tell Ben yes, that works". It shows you the message, and sends it when you say "send it" |
| **Files** | "find my CV", "zip these", "rename it". Nothing is ever overwritten |
| **Big jobs** | "research this, compare three of them and write a report in Word". It shows its plan and asks before it starts |
| **Dictation** | "start dictation", then talk. It writes in any app, with commas and without the "um" |
| **Notes from a video, a lecture or a meeting** | "take notes": the words appear live in Notepad. "Type what she said so far" works after a pause. "Stop taking notes" gives you short notes as a Word document. It hears what the laptop plays, not the room, so ask the others in a meeting first. Not with Gemini |
| **Meetings** | "join my project meeting at 3 with my work account and take notes in Word", with the link copied or on the screen. For Google Meet, Zoom, Teams and Webex in the browser. It joins only when it sees that your microphone and camera are off, and you have to be signed in there already |
| **Research** | "research the best folding bikes under 500 pounds". It runs in the background without opening a page, and you get a Word document with its sources. Not with Gemini |
| **Excel** | "make rows 2, 5 and 9 red", "write the total under it", in the open workbook. It never saves, that stays with you |
| **Windows side by side** | "open Chrome on the left and Brave on the right", "switch them", "move Chrome to desktop 2" |
| **The laptop** | "brightness 60", "dark mode on", "turn on Bluetooth", "take a screenshot", "set a timer for 10 minutes" |
| **What you copied earlier** | "paste the link I copied earlier", "what did I copy today?", "forget what I copied" |
| **Code** | "open my project", "run it", "ask the AI to fix this bug", "commit this", "go to line 40" in VS Code |
| **Claude Code and Codex in VS Code** | "ask Claude in VS Code to write tests for the basket", "what did Codex say?", "is Claude done?". It writes into their panel and sends it, and never over something that you had half written there |
| **Reading code** | "check the code against my requirements document", "write a documentation for this project in Word". This and "fix this bug" need Claude Code, also when Jellivo runs on another AI |
| **Testing a website** | "test the website on localhost 3000 and write a report". It opens up to 12 pages without a window and finds broken links and pictures, errors, slow pages and what doesn't fit on a phone. It clicks and sends nothing |
| **Reminders** | "remind me at 6 to call mum", "tell me when this download is finished", "tell me when Claude is done" |
| **Routines** | "watch me", do a job once, say "done", and Jellivo can repeat it. Or: "when I say work time, open Outlook and put Chrome on the left" |
| **What you always do next** | Choose your Chrome profile three times right after opening Chrome, for example, and Jellivo offers to do both from then on. It does nothing before you say "yes, always" |
| **Drawing and games** | "draw this picture in Paint", "play the dino game", "solve this sudoku" |
| **Taking it back** | "undo that", "that was wrong" |

More that is good to know:

- **It learns.** When you ask for the same thing again and it took the same steps, Jellivo later does it at once, without the AI. You can see and delete all it has learned under the person button.
- **Only your voice.** In Settings you can teach Jellivo your voice, so that it leaves out other people and the television. This is a convenience, not a lock.
- **It works in fewer steps.** Where the AI is sure of the way, it sends all the steps at once. Jellivo waits for each page by itself, leaves out what isn't needed, such as a cookie notice that didn't come up, and checks at the end that it worked. A short new request still takes about five seconds, because most of that is the AI thinking.
- **It copes with words heard wrong.** "Open the cloud" becomes Claude. If you stop in the middle ("click the …"), it waits for the rest. If it left your own voice out, say "that was me".
- **It stays in your browser.** While Brave is in front, "search YouTube for jazz" happens in Brave. Another browser is used only if you name it.
- **It shows you when Claude Code is done** or needs you, without a sound, while you use another app. For this it reads the session files that Claude Code keeps on your laptop, and changes nothing in them. You can turn it off under the person button.
- **In the background.** In many apps, Jellivo works behind your window, so you can go on with something else.

## Use it from your phone

You see the laptop's screen on your iPhone or Android phone, tap on it to click, and talk to Jellivo from anywhere.

In Jellivo's Settings, click **Connect a phone**. It takes you through four steps, and goes on by itself when each is done:

1. It installs [Tailscale](https://tailscale.com), a free program that connects only your own devices. Windows asks whether it may. On a Mac, you install it from the page that opens.
2. Sign in to Tailscale in the page that opens, or make a free account there. A second page can ask you to turn on HTTPS.
3. Install Tailscale on the phone too ([iPhone](https://apps.apple.com/app/tailscale/id1470499037), [Android](https://play.google.com/store/apps/details?id=com.tailscale.ipn)), and sign in to the same account.
4. A code appears. It is a secret: whoever scans it can use your laptop.

`Connect phone.cmd` does the first two steps without the window.

Then, on an **iPhone**: scan the code with the camera. In Safari, tap **Share > Add to Home Screen** to open it like an app.

On **Android** (11 or newer), use the app:

1. On this page, open **Actions > Android app**, choose the newest run with a green tick, and download **PersonalAI-Android** at the bottom. GitHub asks you to sign in for that.
2. Unzip it, send `PersonalAI.apk` to the phone, open it there, and allow the installation.
3. In the app, tap **Scan the code**. If your phone has no Google Play services, paste the link instead.

It keeps listening and speaking while the phone is locked, until you tap Stop. Reminders ring on the laptop, and in the app only while it is open. Each download is signed with another key, so remove the old app before you install a newer one.

The connection stays inside your own Tailscale network. The laptop has to be on, awake and unlocked.

**The native iPhone app** in the `ios` folder is optional. It adds voice while the phone is locked, Siri and the Action button. Download `PersonalAI` from **Actions > iPhone app** in the same way.
It is unsigned, so you install it with your own Apple ID, for example with [Sideloadly](https://sideloadly.io).

## Safety and privacy

Jellivo can use your mouse, keyboard and files, so please read this part.

- **It asks first.** Buttons such as Send, Buy and Delete, every command, and anything typed into a terminal wait for your **Allow**. It doesn't type into password fields.
- **It isn't perfect.** An AI can misread the screen, and a web page can contain text that tries to mislead it. Watch it at first, and close private things before you use it.
- **What leaves your laptop.** Your words and pictures of the screen go to the AI that you use (Anthropic, Google, OpenAI or another). With every agent but Gemini, Chrome's speech recognition sends the sound of your voice to Google. You can turn off "Sees screen".
- **Notes from a video.** While they are taken, the sound that the laptop plays goes to Google to be turned into words, and the words go to the agent you chose. No sound is kept, and the words for a day at most, on the laptop. In a call, ask the others first.
- **What you copy.** Jellivo remembers your last 30 copied texts for a day, only in memory, and forgets them when it closes. The AI sees them only when you ask about them. Passwords and codes are left out where they can be recognised, which isn't always. You can turn it off under the person button.
- **What stays.** Memories, history, settings and voice numbers are in the `data` folder on your laptop. History is deleted after 90 days. `data` is in `.gitignore`: never publish it.
- **Who can connect.** Jellivo listens only on your own laptop. Another AI needs the key from `Connect another AI.cmd`. Treat that key like a password.

## How it is built

```text
 your voice ──> Chrome (speech to text) ─┐
 your phone ───> Tailscale ──────────────┤
                                         v
                      Jellivo's local server (server.py)
                                         │
          ┌──────────────────────────────┼─────────────────────────┐
          v                              v                         v
 plain commands (instant.py)   the agent you chose:        AIs in their own app,
 done at once, without an AI   Claude, Codex, another      such as ChatGPT,
          │                    (mind.py), or Gemini        over MCP (/mcp)
          │                    (brain.py)                          │
          └──────────────────────────────┼─────────────────────────┘
                                         v
                      tools.py: the tools, Allow and undo
                                         v
                      desktop.py: screen, mouse, keyboard
```

| Where | What |
|---|---|
| `assistant/` | The program, in Python. Start with `tools.py` for what Jellivo can do and `mind.py` for how the agent is used. `claude.py` and `agent.py` talk to the agents themselves |
| `web/` | Jellivo's window and the page for phones: plain HTML, CSS and JavaScript, no build step |
| `ios/` | The optional iPhone app, in Swift |
| `android/` | The Android app, in Kotlin. It shows the page from `web/`, and adds pairing and voice behind the lock screen. `./gradlew assembleDebug` builds it |
| `.agents/skills/`, `.claude/skills/` | The skill jellivo-voice-control, the same in both places, because agents look in different ones |
| `tests/` | `uv run python -m pytest`. Checks the choices and what other AIs may do, without touching your screen |

**Adding a tool:** describe it in `DECLARATIONS` in `assistant/tools.py` and write a method called `do_<name>`. To offer it to other AIs too, add its name to `LENT` in `assistant/mind.py`.

**Settings** are in `data/settings.json`. The defaults and what each one means are in `assistant/config.py`, for example the name, the shortcut and the models.

## If something doesn't work

| Problem | Try |
|---|---|
| Nothing happens after `Start.cmd` | Look at the end of `data/log.txt` |
| "Claude Code isn't signed in" | Open a terminal, type `claude`, and sign in |
| "Codex isn't signed in" | Open a terminal, type `codex login`, and sign in. With only the VS Code extension, sign in there |
| "You have chosen to talk through the … app" | Choose the other app in Jellivo's Settings, under Phone |
| It doesn't wake up at "Hey Jellivo" | Settings > "Teach me how you say it" |
| The shortcut is taken by another app | Put for example `"hotkey": "<ctrl>+<alt>+n"` in `data/settings.json` and start Jellivo again |
| Another AI gets "403 Forbidden" | Run `Connect another AI.cmd` again and compare the key |
| Another AI is told "the user pressed stop" | Click the jellyfish or type something to Jellivo, then try again |

## License

[Apache 2.0](LICENSE): use it, change it and share it, and keep the license with it. The speech models and the font come from other projects, listed in [licenses](licenses/README.md).

Ideas came from reading [OpenUltron](https://github.com/codeWithNitish01/OpenUltron), [OpenJarvis](https://github.com/open-jarvis/OpenJarvis),
[Freefall](https://github.com/walidboulanouar/freefall) and OpenSky ([1](https://github.com/saadkamal/opensky), [2](https://github.com/Abhishek764/opensky)). No code was copied.

Jellivo is an independent project. It isn't made or endorsed by Anthropic, OpenAI or Google.
