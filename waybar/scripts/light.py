#!/usr/bin/env python3
# Home Assistant light module. With no arguments it follows the light over the
# websocket API and prints a line on every change. With an argument it sends a
# command: toggle, up, down. The URL and token come from the keyring:
#   secret-tool store --label=... service homeassistant user url
#   secret-tool store --label=... service homeassistant user waybar
import asyncio
import json
import subprocess
import sys
import urllib.request

ENTITY = 'light.cengiz_light'
STEP = 10  # brightness percent per scroll notch
ON, OFF = '󰌵', '󰌶'

def secret(user):
    return subprocess.run(['secret-tool', 'lookup', 'service', 'homeassistant', 'user', user],
                          capture_output=True, text=True).stdout.strip()

URL, TOKEN = secret('url'), secret('waybar')

def command(action):
    service, data = {
        'toggle': ('toggle', {}),
        'up': ('turn_on', {'brightness_step_pct': STEP}),
        'down': ('turn_on', {'brightness_step_pct': -STEP}),
    }[action]
    data['entity_id'] = ENTITY
    req = urllib.request.Request(f'{URL}/api/services/light/{service}', json.dumps(data).encode(),
                                 {'Authorization': f'Bearer {TOKEN}', 'Content-Type': 'application/json'})
    urllib.request.urlopen(req, timeout=5)

def render(state):
    attrs = state.get('attributes', {}) if state else {}
    name = attrs.get('friendly_name', ENTITY)
    s = state['state'] if state else 'unavailable'
    if s == 'on':
        pct = round((attrs.get('brightness') or 0) / 255 * 100)
        rgb = attrs.get('rgb_color')
        text = f"<span color='#{''.join(f'{c:02x}' for c in rgb)}'>{ON}</span>" if rgb else ON
        out = {'text': text, 'tooltip': f'{name}: {pct}%', 'class': 'on'}
    else:
        out = {'text': OFF, 'tooltip': f'{name}: {s}', 'class': s if s == 'off' else 'unavailable'}
    print(json.dumps(out), flush=True)

async def follow():
    import websockets
    ws_url = URL.replace('http', 'ws', 1) + '/api/websocket'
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
                        render(msg['event']['variables']['trigger']['to_state'])
        except (OSError, websockets.exceptions.WebSocketException):
            render(None)
            await asyncio.sleep(10)

if len(sys.argv) > 1:
    command(sys.argv[1])
else:
    asyncio.run(follow())
