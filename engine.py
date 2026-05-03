import bpy
import asyncio
import time
import socket
import os
import struct
import numpy as np
from traceback import print_exc
import cbor2 as cbor
from bpy.types import (
    RenderEngine,
    Panel,
    World,
)
from . import (
    butils,
    props,
    export,
)

start_time = time.time()

#blenclient = Blenclient()


#class Blenclient:
#    def __init__(self):
#        self._pid = os.posix_spawnp('blenserv', ('blenserv',), None, file_actions=[
#            (os.POSIX_SPAWN_CLOSE, 0),
#            (os.POSIX_SPAWN_CLOSE, 1),
#            (os.POSIX_SPAWN_CLOSE, 2),
#        ])
#
#    def __del__(self):
#        if self._pid <= 0: return
#        try:
#            import signal as S
#            pid, _sta = os.waitpid(self._pid, os.WNOHANG)
#            if pid != self._pid:
#                os.kill(self._pid, S.SIGTERM)
#                os.waitpid(self._pid, 0)
#        except ChildProcessError:
#            pass


class SapphireEngine(RenderEngine):
    '''A Render Engine using Blender Internal 2.79b
    '''
    bl_idname = 'SAPPHIRE'
    bl_label = 'Sapphire'

    bl_use_preview = False
    bl_use_eevee_viewport = True
    bl_use_postprocess = True

    bl_use_shading_nodes_custom = False

    @staticmethod
    def get_pass_chans(_sce, srl):
        _pass_chan_map = {
            'Combined': ('RGBA', 'COLOR'),
            'Depth': ('Z', 'VALUE'),
            'Color': ('RGBA', 'COLOR'), # Albedo
            'Normal': ('XYZ', 'VECTOR'),
        }
        return {
            pa: _pass_chan_map[pa]
            for pa in props.getprop(srl, 'Layer', 'use_passes')
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

    def __del__(self):
        if hasattr(super(), '__del__'): super().__del__()

    def update_render_passes(self, scene, layer):
        for name, (chans, typ) in SapphireEngine.get_pass_chans(scene, layer).items():
            self.register_pass(scene, layer, name, len(chans), chans, typ)

    async def async_render(self, depsgraph):
        loop = asyncio.get_running_loop()
        sce = depsgraph.scene
        lay = depsgraph.view_layer

        for name, (chans, _typ) in SapphireEngine.get_pass_chans(sce, lay).items():
            self.add_pass(name, len(chans), chans)

        params = await export.export_scene(depsgraph, uid=os.getpid())

        msg = cbor.dumps({
            'type': 'render',
            **params,
        })

        xsch, ysch, size = params['xsch'], params['ysch'], params['size']
        ow, oh = (
            int(xsch * (size / 100.0)),
            int(ysch * (size / 100.0))
        )

        render = self.begin_result(0,0,ow,oh)
        passes = {}
        held_fds = []

        done = asyncio.Event()

        def process_msg(res, file=None):
            if self.test_break():
                self.end_result(render, cancel=True)
                done.set()
                return

            rt = res.get('type', None)
            match rt:
                case 'pass':
                    pn = res['name']
                    held_fds.append(file)
                    passes[pn] = np.memmap(
                        file,
                        dtype=np.float32,
                        mode='r',
                        shape=(oh*ow*res['chans'],)
                    )
                case 'update'|'done':
                    for pn in passes.keys():
                        render.layers[0].passes[pn].rect.foreach_set(passes[pn])

                    if rt == 'done':
                        self.end_result(render)
                        done.set()
                    else:
                        self.update_result(render)
                case 'error':
                    self.report({'ERROR'}, res["value"])
                    self.end_result(render, cancel=True)
                    done.set()
                case 'progress':
                    self.update_progress(res['value'])

        sock = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET|socket.SOCK_NONBLOCK)
        sock.connect('/tmp/blenserv.sock')

        sock.send(msg)
        sock.shutdown(socket.SHUT_WR)

        def on_rd():
            msg, fds, *_ = socket.recv_fds(sock, 0x8000, 1)
            if not len(msg): return

            try:
                process_msg(cbor.loads(msg), file=open(fds[0], 'r') if len(fds) else None)
            except:
                done.set()
                raise

        try:
            loop.add_reader(sock, on_rd)
            await done.wait()
        finally:
            loop.remove_reader(sock)
            for f in held_fds: f.close()
            sock.shutdown(socket.SHUT_RD)
            sock.close()

    def render(self, depsgraph):
        try:
            loop = asyncio.get_event_loop()
        except:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

        try:
            loop.run_until_complete(self.async_render(depsgraph))
        except:
            print_exc()
            raise


def get_panels():
    exclude_panels = {'VIEWLAYER_PT_filter', 'VIEWLAYER_PT_layer_passes'}
    for panel in bpy.types.Panel.__subclasses__():
        if hasattr(panel, 'COMPAT_ENGINES') and 'BLENDER_RENDER' in panel.COMPAT_ENGINES:
            if panel.__name__ not in exclude_panels: yield panel


def register_panels():
    for p in get_panels(): p.COMPAT_ENGINES.add('SAPPHIRE')
    include_panels = {
        'MATERIAL_PT_preview',
        'EEVEE_MATERIAL_PT_context_material',
        'EEVEE_MATERIAL_PT_surface',
        #'EEVEE_MATERIAL_PT_volume',
        'EEVEE_MATERIAL_PT_settings',
        #'EEVEE_WORLD_PT_surface',
    }
    for pn in include_panels: getattr(bpy.types, pn).COMPAT_ENGINES.add('SAPPHIRE')


def register():
    register_panels()
    bpy.utils.register_class(SapphireEngine)


def unregister():
    bpy.utils.unregister_class(SapphireEngine)
