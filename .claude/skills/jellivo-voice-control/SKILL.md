---
name: jellivo-voice-control
description: Set up voice control of Jellivo. Lets the customer choose the phone app they talk through (iPhone or Android) and the one agent that handles their voice requests (Claude, Codex, Gemini or another agent). Use it when they want to set up, change or check either of these.
---

# Jellivo voice control

This skill lets the customer control Jellivo by voice, from either phone app, and lets them choose which agent handles the voice requests. It works with any agent that can read this skill and run a command, such as Claude, Codex, Gemini or another agent.

## Choices for the customer

1. **Phone app:** the iPhone app or the Android app.
2. **Agent:** the one agent that handles voice requests: Claude, Codex, Gemini or another agent.

## Steps

Run the commands in Jellivo's folder, the one with `Start.cmd`. On a Mac, use the `.command` file wherever this says `.cmd`.

1. Look at what is chosen now: `uv run --no-dev python -m assistant.choose`
2. Ask the customer which phone app they use: iPhone or Android.
3. Ask the customer which agent they want to use for voice requests: Claude, Codex, Gemini or another agent. Skip a question that they have answered already.
4. Save both choices. Jellivo uses them at once if it is running, and next time:

   ```
   uv run --no-dev python -m assistant.choose --phone iphone --agent claude
   ```

   - `--phone` is `iphone` or `android`.
   - `--agent` is `claude`, `codex`, `gemini` or `other`.
   - For another agent, add the command that starts it. It has to speak the Agent Client Protocol: `--agent other --command "opencode acp"`
   - To change only one of the two, leave the other out.
5. Do what the answer lists under "Still to do", so that the app and the agent are really connected:
   - **The agent isn't signed in, or has no key.** The customer signs in or pastes the key themselves, in that agent's own window or in Jellivo's Settings.
   - **The phone isn't connected.** The customer starts Jellivo with `Start.cmd`, double-clicks `Connect phone.cmd`, opens Settings in Jellivo, presses "Show pairing code" and scans it with the phone. The README says how to get each app.
6. Run the command from step 1 again, and tell the customer which app and which agent are now in use. If something is still to do, say that too.

## Rules

- Only one phone app and one agent are active at a time. A change replaces the earlier choice.
- Never store passwords, keys or codes in this skill. Never ask the customer to tell you one, either.
- If the customer's choice is not clear, ask one short question before changing anything.

## Sources

- Customer request for the Jellivo voice control options, written in the Jellivo project message for Claude Code.
