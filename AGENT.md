# Controlling the iPhone: guide for AI agents

A real iPhone (the owner's own phone, with real data) is controlled through
an ESP32 (Bluetooth mouse + keyboard). The screen comes in via AirPlay.
Use the MCP tools (`iphonectl mcp`) or the `iphonectl` command.

## Before you start
```
iphonectl status        # must say: connected yes, and name the phone
```
On "daemon is not running", "no mirrored frame" or "not connected": stop and tell the human.
`iphonectl doctor` explains what is wrong.

## Coordinates
- iPhone **points** of the active phone, origin top left, portrait. The size depends
  on the model (393 × 852 on an iPhone 15 Pro); `iphonectl status` and every MCP
  screenshot state it.
- `iphonectl screenshot /tmp/iphone.png --points --grid 50` (or the MCP `screenshot`
  tool) gives an image of exactly that size: **image pixel = tap coordinate**.

## Loop
1. Look: take a screenshot (grid helps reading coordinates).
2. Find the centre of the button or field.
3. Do one action:
   - `iphonectl tap X Y` (usually under 1 s; the pointer may wiggle: normal)
   - `iphonectl doubletap X Y`, `iphonectl longpress X Y [ms]`
   - `iphonectl swipe X Y DX DY` (scroll content up: `swipe 196 600 0 -300`)
   - `iphonectl scroll N` (N > 0 up)
   - `iphonectl type TEXT` (ASCII, US layout; umlauts are skipped and reported)
   - `iphonectl key NAME`: ENTER, TAB, ESC, BACKSPACE, UP/DOWN/LEFT/RIGHT,
     GUI+H (home), GUI+SPACE (search)
4. Wait about 1 s for animations, then screenshot again and check.

Output starting with `OK` = done. `Error: …` = not done; read the message.

## Rules
- Always look first, act, then look again.
- Never buy, send, delete or confirm anything unless the human asked for exactly that.
- At passcode or password prompts: stop and ask the human.
- Portrait only. If something gets stuck: `iphonectl release`.
