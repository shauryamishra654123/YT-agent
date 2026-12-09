import asyncio

import edge_tts


async def _tts(text, voice, rate, out):
    await edge_tts.Communicate(text, voice, rate=rate).save(str(out))


def synth(text, out, cfg):
    asyncio.run(_tts(text, cfg["voice"]["name"], cfg["voice"]["rate"], out))
