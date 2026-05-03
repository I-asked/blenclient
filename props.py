import bpy
import os
import signal
import socket
import struct
from functools import (
    reduce,
    partial,
)
from traceback import print_exc
import cbor2 as cbor
from itertools import chain
from mathutils import (
    Color,
    Vector,
)
from bpy.props import (
    EnumProperty,
    StringProperty,
    PointerProperty,
    CollectionProperty,
)
from bpy.types import (
    bpy_prop_array,
    bpy_prop_collection,
    bpy_struct,
    Operator,
    PropertyGroup,
    Panel,
    ViewLayer,
    Material,
    Scene,
    Texture,
    Image,
)

BL_CONTEXT_NAMES = {
    'Render': 'render',
    'Output': 'output',
}

BL_CONTEXTS = {
    'ViewLayer': 'view_layer',
    'Render': 'scene',
    'Output': 'scene',
    'Scene': 'scene',
    'World': 'scene.world',
    'Light': 'object.data',
}

CONTEXTS = {
    'Render': 'Scene',
    'Output': 'Scene',
    #'Material': None,
    #'MaterialTextureSlot': None,
}

NODE_TYPES = ('Material',)

SETTERS = {
    ('ViewLayer','Layer','use_passes'): lambda _p,c:bpy.app.timers.register(lambda:Scene.update_render_engine()),
}


def getprop(obj, group, name):
    if group == '':
        v = getattr(obj, name)
    else:
        v = getattr(getattr(obj, 'SAPPHIRE_'+group.replace(' ','_').lower()), name)

    def _trivialize(v):
        if isinstance(v, Color) or isinstance(v, Vector): v = [*v]
        if type(v) in (set,tuple): v = [*v]
        if type(v) not in (str,dict,list,bool,int,float):
            print(f'{group}.{name} is of type {type(v)}!')
        return v

    if isinstance(v, bpy_prop_array) or isinstance(v, bpy_prop_collection):
        v = [
            [
                getprop(i, g, n)
                for c,g,n in allprops()
                if i.__class__.__name__ == c
            ] if isinstance(i, bpy_struct) else _trivialize(i)
            for i in v
        ]
    elif isinstance(v, bpy_struct):
        v = [
            getprop(v, g, n)
            for c,g,n in allprops()
            if v.__class__.__name__ == c
        ]

    return _trivialize(v)


def _allprops():
    global all_props
    for p in all_props: yield p


def allprops():
    global all_props
    for p in all_props:
        c = p['context']
        g = p['group']
        n = p['name']
        yield c,g,n


def fetch_props():
    pid = 0
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        sock.connect('/tmp/blenserv.sock')

        msg = cbor.dumps({ 'type': 'props' })
        sock.send(msg)
        sock.shutdown(socket.SHUT_WR)

        msg = sock.recv(0x8000)
        res = cbor.loads(msg)

        sock.shutdown(socket.SHUT_RD)
        sock.close()

        return list(sorted(res['props'], key=lambda p: f"{p['group']} {p['name']}"))
    except:
        print_exc()
        raise


def _get_group(c, g):
    global all_props, all_groups, all_panels
    if (c,g) in all_groups.keys(): return all_groups[c,g]

    props = [
        p
        for p in all_props
        if p['context'] == c and p['group'] == g
    ]
    GroupClass = all_groups[c,g] = type('Sapphire'+c+g.replace(' ',''), (PropertyGroup,), {
        '__annotations__': {
            p['name']: _make_prop(p)
            for p in props
        },
    })

    bpy.utils.register_class(GroupClass)
    return GroupClass


def _make_prop(p):
    global all_props, all_groups, all_panels

    P = getattr(bpy.props, p['type']+'Property')
    c,g,n = p['context'],p['group'],p['name']
    args = p.get('args', {})

    if p['type'] in {'Pointer','Collection'}:
        tn = args['type']
        if hasattr(bpy.types, tn):
            rtype = getattr(bpy.types, tn)
        elif tn in set(p['context'] for p in all_props):
            rtype = _get_group(tn, next(p['group'] for p in all_props if p['context'] == tn))
        else:
            raise KeyError('Ref prop points to unknown type')

        return P(name=p.get('label', ''), description=p.get('desc', ''), type=rtype)

    if (c,g,n) in SETTERS.keys():
        args['update'] = SETTERS[c,g,n]

    if 'items' in args.keys():
        args['items'] = [*map(tuple, args['items'])]
        if 'options' in args.keys():
            opts = args['options'] = set(args['options'])
            if 'ENUM_FLAG' in opts and 'default' in args.keys():
                dint = args['default']
                dset = set()
                for (iden,_name,_desc,val) in args['items']:
                    if dint & val: dset.add(iden)
                args['default'] = dset

    return P(name=p.get('label', ''), description=p.get('label', ''), **args)


def register():
    global all_props, all_groups, all_panels
    all_props = fetch_props()
    all_groups = {}
    all_panels = {}

    for c,g in set( ((p['context'],p['group']) for p in all_props if p['label'] != '') ):
        cxt_class = CONTEXTS.get(c, c)
        if not isinstance(cxt_class, str): continue

        if c in BL_CONTEXTS.keys():
            *cxt_q, cxt_name = BL_CONTEXTS[c].split('.')
        else:
            cxt_name = cxt_class.lower()
            cxt_q = ()

        CxtClass = getattr(bpy.types, cxt_class)

        if len(g):
            GroupClass = _get_group(c, g)
            gid = 'SAPPHIRE_'+g.replace(' ','_').lower()
            setattr(CxtClass, gid, PointerProperty(type=GroupClass))
        else:
            gid = None

        if c in NODE_TYPES: continue

        props = [
            p
            for p in all_props
            if p['context'] == c and p['group'] == g
        ]

        has_toggle = any(p['name'] == 'enabled' for p in props)

        def _make_draw(cxt_q, cxt_name, gid, c, g, has_toggle):
            _all_props = all_props
            props = [
                p
                for p in _all_props
                if p['context'] == c and p['group'] == g
            ]
            def draw(self, cxt):
                lyt = self.layout

                if gid is not None:
                    grp = reduce(getattr, (*cxt_q, cxt_name, gid), cxt)
                else:
                    grp = reduce(getattr, (*cxt_q, cxt_name), cxt)

                if has_toggle: lyt.enabled = grp.enabled

                for prop in props:
                    if has_toggle and prop['name'] == 'enabled':
                        continue
                    if len(prop['label']):
                        lyt.prop(grp, prop['name'])
            return draw

        pan_id = f"SAPPHIRE_{cxt_class.upper()}_PT_{(g or c).replace(' ','_').lower()}"
        cmembers = {
            'bl_idname': pan_id,
            'bl_label': f'Sapphire {g or c}',
            'bl_space_type': 'PROPERTIES',
            'bl_region_type': 'WINDOW',
            'bl_context': BL_CONTEXT_NAMES.get(c, cxt_name),
            'COMPAT_ENGINES': {'SAPPHIRE'},
            'draw': _make_draw(cxt_q, cxt_name, gid, c, g, has_toggle),
        }
        if has_toggle:
            def _make_draw_header(cxt_q, cxt_name, gid, c):
                def draw_header(self, cxt):
                    lyt = self.layout
                    if gid is not None:
                        grp = reduce(getattr, (*cxt_q, cxt_name, gid), cxt)
                    else:
                        grp = reduce(getattr, (*cxt_q, cxt_name), cxt)
                    lyt.prop(grp, 'enabled', text='')
                return draw_header
            cmembers['draw_header'] = _make_draw_header(cxt_q, cxt_name, gid, c)
        PanelClass = all_panels[c,g] = type(pan_id, (Panel,), cmembers)
        bpy.utils.register_class(PanelClass)


def unregister():
    global all_props, all_groups, all_panels
    for C in [
        *all_groups.values(),
        *all_panels.values(),
    ]:
        bpy.utils.unregister_class(C)
