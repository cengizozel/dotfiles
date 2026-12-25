#!/usr/bin/env python3
# Home Assistant light module. With no arguments it follows the light over the
# websocket API and prints a line on every change. With an argument it sends a
# command: toggle, up, down. The URL and token come from the keyring:
#   secret-tool store --label=... service homeassistant user url
#   secret-tool store --label=... service homeassistant user waybar
import asyncio
import fcntl
import json
import os
import subprocess
import sys
import time
import urllib.request

ENTITY = 'light.cengiz_light'
STEP = 10  # brightness percent per scroll notch
CACHE = os.path.join(os.environ.get('XDG_RUNTIME_DIR', '/tmp'), 'waybar-light.json')
ON, OFF = '󰌵', '󰌶'
PERCENT_FOR = 1.5  # seconds to show the percent after a change

def secret(user):
    return subprocess.run(['secret-tool', 'lookup', 'service', 'homeassistant', 'user', user],
                          capture_output=True, text=True).stdout.strip()

URL, TOKEN = secret('url'), secret('waybar')

def api(path, data=None):
    req = urllib.request.Request(f'{URL}/api/{path}', json.dumps(data).encode() if data else None,
                                 {'Authorization': f'Bearer {TOKEN}', 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.load(r)

def command(action):
    if action == 'toggle':
        api('services/light/toggle', {'entity_id': ENTITY})
        return
    # Scroll steps queue behind a lock and build on the last target, because the
    # bulb fades for a moment and Home Assistant keeps reporting the old value.
    with open(CACHE, 'a+') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        try:
            cached = json.loads(f.read())
        except ValueError:
            cached = {}
        if 'pct' in cached and time.time() - cached['time'] < 3:
            pct = cached['pct']
        else:
            state = api(f'states/{ENTITY}')
            on = state['state'] == 'on'
            pct = round((state['attributes'].get('brightness') or 0) / 255 * 100) if on else 0
        # Snap to the next multiple of STEP, with 1% as the floor.
        if action == 'up':
            target = min(100, (pct // STEP + 1) * STEP)
        else:
            target = max(1, (pct - 1) // STEP * STEP)
        api('services/light/turn_on', {'entity_id': ENTITY, 'brightness_pct': target})
        f.seek(0)
        f.truncate()
        f.write(json.dumps({'pct': target, 'time': time.time()}))

def render(state, show_percent=False):
    s = state['state'] if state else 'unavailable'
    if s == 'on':
        attrs = state['attributes']
        rgb = attrs.get('rgb_color')
        if show_percent:
            text = f"{round((attrs.get('brightness') or 0) / 255 * 100)}%"
        else:
            text = f"<span color='#{''.join(f'{c:02x}' for c in rgb)}'>{ON}</span>" if rgb else ON
        out = {'text': text, 'class': 'percent' if show_percent else 'on'}
    else:
        out = {'text': OFF, 'class': s if s == 'off' else 'unavailable'}
    print(json.dumps(out), flush=True)

async def follow():
    import websockets
    ws_url = URL.replace('http', 'ws', 1) + '/api/websocket'
    revert = None
    while True:
        try:
            async with websockets.connect(ws_url) as ws:
                await ws.recv()
                await ws.send(json.dumps({'type': 'auth', 'access_token': TOKEN}))
                if json.loads(await ws.recv()).get('type') != 'auth_ok':
                    render(None)
                    return
                await ws.send(json.dumps({'id': 1, 'type': 'get_states'}))
                await ws.send(json.dumps({'id': 2, 'type': 'subscribe_trigger',
                                          'trigger': {'platform': 'state', 'entity_id': ENTITY}}))
                async for raw in ws:
                    msg = json.loads(raw)
                    if msg.get('id') == 1 and msg.get('type') == 'result':
                        render(next((s for s in msg['result'] if s['entity_id'] == ENTITY), None))
                    elif msg.get('type') == 'event':
                        # Show the percent after a change, then the icon again,
                        # like the volume module. No tooltip: GTK re-showing it
                        # on every update swallows the next scroll event.
                        state = msg['event']['variables']['trigger']['to_state']
                        render(state, show_percent=True)
                        if revert:
                            revert.cancel()
                        revert = asyncio.get_running_loop().call_later(PERCENT_FOR, render, state)
        except (OSError, websockets.exceptions.WebSocketException):
            render(None)
            await asyncio.sleep(10)

if len(sys.argv) > 1:
    command(sys.argv[1])
else:
    asyncio.run(follow())
