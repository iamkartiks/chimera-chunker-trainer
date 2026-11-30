"""Generate user-authorized ElevenLabs audio; never log or persist the API key."""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

root = Path(__file__).resolve().parent
env = Path('/Users/osho/Desktop/local-workspace/zeno-workspace/chimera/zeno-feature-videos/.env')
key = None
for line in env.read_text().splitlines():
    name, sep, value = line.partition('=')
    if sep and name.strip() == 'ELEVENLABS_API_KEY':
        key = value.strip().strip('"\'')
if not key:
    raise SystemExit('ELEVENLABS_API_KEY not found')


def generate(url, payload, output):
    if output.exists():
        print('Reusing', output.name, flush=True)
        return
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method='POST',
        headers={'xi-api-key': key, 'Content-Type': 'application/json', 'Accept': 'audio/mpeg'})
    try:
        with urllib.request.urlopen(req, timeout=180) as response:
            data = response.read()
    except urllib.error.HTTPError as exc:
        print('Audio service HTTP status:', exc.code, file=sys.stderr)
        raise SystemExit(1)
    output.write_bytes(data)
    print('Generated', output.name, len(data), 'bytes', flush=True)


for i, scene in enumerate(json.loads((root / 'narration.json').read_text())):
    generate('https://api.elevenlabs.io/v1/text-to-speech/JBFqnCBsd6RMkjVDRZzb?output_format=mp3_44100_128',
             {'text': scene['voice'], 'model_id': 'eleven_flash_v2_5',
              'voice_settings': {'stability': 0.55, 'similarity_boost': 0.75}},
             root / 'public' / ('voice%02d.mp3' % i))

generate('https://api.elevenlabs.io/v1/music?output_format=mp3_44100_128',
         {'prompt': 'Subtle instrumental ambient technology documentary underscore, warm soft synth pads, gentle evolving arpeggios, no drums, understated, steady, thoughtful, no vocals',
          'music_length_ms': 90000, 'force_instrumental': True}, root / 'public' / 'music.mp3')
