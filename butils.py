import bpy
import asyncio

__all__ = [ 'run_in_main' ]


async def run_in_main(code):
    loop = asyncio.get_running_loop()
    ev = asyncio.Event()
    def waitfor():
        try:
            code()
        finally:
            loop.call_soon_threadsafe(ev.set)
    bpy.app.timers.register(waitfor)
    await ev.wait()
