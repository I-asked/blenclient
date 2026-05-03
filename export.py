import bpy
import asyncio
import os
from pathlib import Path
from itertools import chain
from tempfile import (
    NamedTemporaryFile,
)
import numpy as np
import cbor2 as cbor
from bpy.types import (
    RenderEngine,
    Panel,
    World,
)
from . import (
    butils,
    props,
)


async def export_alembic(abc_fn, sce, srl):
    def _export_alembic():
        with bpy.context.temp_override(scene=sce, view_layer=srl):
            bpy.ops.wm.alembic_export(
                filepath=abc_fn,
                check_existing=False,
                visible_objects_only=True,
                vcolors=True,
                face_sets=True,
                apply_subdiv=True
            )

    await butils.run_in_main(_export_alembic)


async def export_scene(dag, uid):
    sce = dag.scene
    lay = dag.view_layer

    r = sce.render
    xsch, ysch, size = (
        r.resolution_x,
        r.resolution_y,
        r.resolution_percentage,
    )
    wo = sce.world

    insns = dag.object_instances
    objs = list({
        i.object
        for i in insns
    })
    mats = list({
        s.material
        for s in chain.from_iterable(
            (o.material_slots for o in objs)
        )
    })

    def _get_mat_context(m, strict=True):
        if not m.use_nodes: return None
        out = m.node_tree.get_output_node('ALL').inputs['Surface']
        if not out.is_linked: return None
        inp, = out.links
        inp = inp.from_node
        if inp is None: return None
        if strict and inp.bl_idname != 'SapphireNodeMaterial': return None
        return inp

    _mapmap = {
        'base color': 'diffuse',
    }

    def _get_mat_mtex(m):
        inp = _get_mat_context(m, False)
        if inp is None: return []
        for sl in inp.inputs:
            if not sl.is_linked: continue
            lead, = sl.links
            lead = lead.from_node
            match sl.bl_idname,lead.bl_idname:
                case 'NodeSocketColor','ShaderNodeTexImage':
                    image = lead.image.filepath_from_user()
                    iden = sl.identifier.split('.',1)[0].lower()
                    iden = _mapmap.get(iden, iden)
                    print(f'found texture for \"{iden}\" of mat {m.name}')
                    yield iden,image
                case 'NodeSocketFloat','ShaderNodeTexImage':
                    image = lead.image.filepath_from_user()
                    iden = sl.identifier.replace('.','_').lower()
                    iden = _mapmap.get(iden, iden)
                    print(f'found texture for \"{iden}\" of mat {m.name}')
                    yield iden,image
                case so,tex:
                    print(f'Unsupported combo {so}/{tex}')

    abc_fn = f'/tmp/blenclient_{uid}.abc'
    await export_alembic(abc_fn, sce, lay)

    cmap = {
        'ViewLayer': lay,
        'Render': sce,
        'Output': sce,
        'Scene': sce,
        'World': wo,
    }
    data = {
        'file': abc_fn,
        'frame': sce.frame_current_final,
        'xsch': xsch,
        'ysch': ysch,
        'size': size,
        'props': [
            { 'c': c, 'g': g, 'n': n, 'v': props.getprop(cmap[c],g,n) }
            for c,g,n in props.allprops()
            if c in cmap.keys()
        ],
        'lights': {
            f'{i.object.data.name}.{i.random_id}': {
                'type': i.object.data.type,
                'wmat': list(chain.from_iterable(i.matrix_world)),
                'props': [
                    { 'c': c, 'g': g, 'n': n, 'v': props.getprop(i.object.data,g,n) }
                    for c,g,n
                    in props.allprops()
                    if c == 'Light' or c == i.object.data.__class__.__name__
                ],
            }
            for i in insns
            if i.object.type == 'LIGHT'
        },
        'mats': {
            m.name: {
                'props': [
                    { 'c': c, 'g': g, 'n': n, 'v': props.getprop(_get_mat_context(m),g,n) }
                    for c,g,n in props.allprops()
                    if _get_mat_context(m) is not None and c == 'Material'
                ],
                'mtex': dict(_get_mat_mtex(m))
            }
            for m in mats
        },
    }
    if sce.camera: data['cam'] = sce.camera.name
    return data
