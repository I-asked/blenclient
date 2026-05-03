import bpy
import asyncio
import time
import socket
import os
import struct
from traceback import print_exc
from bpy.types import (
    NodeTree,
    Node,
    NodeOutputs,
    PropertyGroup,
)
from bpy.props import (
    PointerProperty,
    BoolProperty,
)
from bl_ui import (
    node_add_menu,
)
from . import (
    butils,
    props,
)


class SapphireNode:
    props: dict

    @classmethod
    def poll(cls, tree): return bpy.context.scene.render.engine == 'SAPPHIRE'

    def init(self, cxt):
        self.outputs.new('NodeSocketShader', 'Shader')
        for g,ps in self.props.items():
            for p in ps:
                lab = f"{g} {p['label']}"
                nid = f"{g.replace(' ','_').lower()}.{p['name']}"
                match p['type'],p['args'].get('subtype', None):
                    case 'Float',_:
                        self.inputs.new('NodeSocketFloat', lab, identifier=nid)
                    case 'FloatVector','COLOR':
                        self.inputs.new('NodeSocketColor', lab, identifier=nid)
                    case 'FloatVector',_:
                        self.inputs.new('NodeSocketVector', lab, identifier=nid)

    def socket_value_update(self, cxt):
        for inp in self.inputs:
            grp,id = inp.identifier.split('.')
            setattr(
                getattr(self, 'SAPPHIRE_'+grp),
                id,
                getattr(self, f'{grp}_{id}')
            )

    def draw_buttons_ext(self, cxt, lyt):
        for g,ps in self.props.items():
            cxa = getattr(self, 'SAPPHIRE_'+g.replace(' ','_').lower()) if len(g) else self
            row = lyt.row()
            show = True
            if 'enabled' in {p['name'] for p in ps}:
                row.prop(cxa, 'enabled', text='')
                show = cxa.enabled
            row.label(text=g)
            if show:
                for p in ps:
                    if p['name'] == 'enabled': continue
                    lyt.prop(cxa, p['name'])


classes = []


def draw_add_menu(self, cxt):
    lyt = self.layout
    if bpy.context.scene.render.engine != 'SAPPHIRE': return
    for c in classes: node_add_menu.add_node_type(lyt, c.bl_idname)


def register():
    from bpy.utils import register_class
    for n in props.NODE_TYPES:
        NodeClass = type(f'SapphireNode{n}', (SapphireNode,Node), {
            'bl_idname': f'SapphireNode{n}',
            'bl_label': f'Sapphire {n}',
            'context': n,
            'props': {
                gr: [ p for p in props._allprops() if p['context'] == n and p['group'] == gr ]
                for cx,gr,_n in props.allprops() if cx == n
            },
            '__annotations__': {
                ('SAPPHIRE_'+g.replace(' ','_').lower()): PointerProperty(type=props._get_group(n,g))
                for g in {gr for cx,gr,_n in props.allprops() if cx == n}
            },
        })
        register_class(NodeClass)
        classes.append(NodeClass)
    bpy.types.NODE_MT_add.append(draw_add_menu)


def unregister():
    from bpy.utils import unregister_class
    for cls in reversed(classes):
        unregister_class(cls)
    bpy.types.NODE_MT_add.remove(draw_add_menu)
