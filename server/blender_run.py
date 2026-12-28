"""Runs inside Blender, without a window and with low rights: an empty scene, the model's script, a camera and light when the script has none, one picture, .blend and .glb.
blender --background --factory-startup --python blender_run.py -- script.py out_folder name"""
import json
import math
import sys
import traceback
from pathlib import Path

import bpy
from mathutils import Vector

script, out, name = sys.argv[sys.argv.index("--") + 1:]
out = Path(out)
say = {"ok": False}


# ---------- short words for scripts ----------
def rgb(c):
    if isinstance(c, str):
        c = [int(c.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        c = [x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in c]
    return (*c[:3], 1)


def mat(color="#cccccc", rough=.6, metal=0, glow=0):
    key = f"{color} {rough} {metal} {glow}"
    m = bpy.data.materials.get(key)
    if not m:
        m = bpy.data.materials.new(key)
        m.use_nodes = True
        p = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs
        p["Base Color"].default_value, p["Roughness"].default_value, p["Metallic"].default_value = rgb(color), rough, metal
        if glow:
            p["Emission Color"].default_value, p["Emission Strength"].default_value = rgb(color), glow
        m.diffuse_color = rgb(color)
    return m


def _made(name, size, at, turn, color, bevel, look):
    o = bpy.context.object
    o.name, o.location, o.rotation_euler = name, at, [math.radians(x) for x in turn]
    if size:
        o.scale = size
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if bevel:
        b = o.modifiers.new("Bevel", "BEVEL")
        b.width, b.segments = bevel, 3
    o.data.materials.append(color if isinstance(color, bpy.types.Material) else mat(color, **look))
    return o


def box(name, size, at=(0, 0, 0), color="#cccccc", turn=(0, 0, 0), bevel=0, **look):
    bpy.ops.mesh.primitive_cube_add(size=1)
    return _made(name, size, at, turn, color, bevel, look)


def cyl(name, radius, height, at=(0, 0, 0), color="#cccccc", turn=(0, 0, 0), bevel=0, sides=48, **look):
    bpy.ops.mesh.primitive_cylinder_add(radius=radius, depth=height, vertices=sides)
    return _made(name, None, at, turn, color, bevel, look)


def cone(name, radius, height, at=(0, 0, 0), color="#cccccc", turn=(0, 0, 0), top=0, sides=48, **look):
    bpy.ops.mesh.primitive_cone_add(radius1=radius, radius2=top, depth=height, vertices=sides)
    return _made(name, None, at, turn, color, 0, look)


def ball(name, radius, at=(0, 0, 0), color="#cccccc", size=None, **look):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=radius, segments=48, ring_count=24)
    bpy.ops.object.shade_smooth()
    return _made(name, size, at, (0, 0, 0), color, 0, look)


def ring(name, radius, thick, at=(0, 0, 0), color="#cccccc", turn=(0, 0, 0), **look):
    bpy.ops.mesh.primitive_torus_add(major_radius=radius, minor_radius=thick)
    bpy.ops.object.shade_smooth()
    return _made(name, None, at, turn, color, 0, look)


def text(name, words, size, at=(0, 0, 0), color="#ffffff", turn=(90, 0, 0), depth=.02, **look):
    bpy.ops.object.text_add()
    o = bpy.context.object
    o.data.body, o.data.size, o.data.extrude, o.data.align_x, o.data.align_y = words, size, depth, "CENTER", "CENTER"
    return _made(name, None, at, turn, color, 0, look)


def ground(color="#5a8f4a", size=60):
    bpy.ops.mesh.primitive_plane_add(size=size)
    return _made("Ground", None, (0, 0, 0), (0, 0, 0), color, 0, {"rough": .95})


def sky(color="#a9c9e8", strength=1.0):
    w = bpy.context.scene.world or bpy.data.worlds.new("World")
    bpy.context.scene.world = w
    w.use_nodes = True
    b = next((n for n in w.node_tree.nodes if n.type == "BACKGROUND"), None)
    if b:
        b.inputs[0].default_value, b.inputs[1].default_value = rgb(color), strength
    sky.done = True


def lamp(at, power=300, color="#fff1d6", size=1.5):
    d = bpy.data.lights.new("Lamp", "AREA")
    d.energy, d.color, d.size = power, rgb(color)[:3], size
    o = bpy.data.objects.new("Lamp", d)
    bpy.context.scene.collection.objects.link(o)
    o.location, o.rotation_euler = at, (-Vector(at)).to_track_quat("-Z", "Y").to_euler()
    return o


def camera(at, look=(0, 0, 1), lens=40):
    c = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    bpy.context.scene.collection.objects.link(c)
    c.location, c.data.lens, c.data.clip_end = at, lens, 2000
    c.rotation_euler = (Vector(look) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.camera = c
    return c


WORDS = {f.__name__: f for f in (mat, box, cyl, cone, ball, ring, text, ground, sky, lamp, camera)}


def merged(objs):
    """Everything as one mesh with vertex colours, for the viewer in the chat."""
    dg, vs, fs, cs = bpy.context.evaluated_depsgraph_get(), [], [], []
    for o in objs:
        e = o.evaluated_get(dg)
        try:
            me = e.to_mesh()
        except RuntimeError:
            continue
        n, cols = len(vs), [tuple(s.material.diffuse_color) if s.material else (.8, .8, .8, 1) for s in o.material_slots] or [(.8, .8, .8, 1)]
        for i, s in enumerate(o.material_slots):  # colours set through nodes count too
            p = next((x for x in (s.material.node_tree.nodes if s.material and s.material.node_tree else ()) if x.type == "BSDF_PRINCIPLED"), None)
            if p:
                cols[i] = tuple(p.inputs["Base Color"].default_value)
        vs += [o.matrix_world @ v.co for v in me.vertices]
        for f in me.polygons:
            fs.append([n + i for i in f.vertices])
            cs.append(cols[min(f.material_index, len(cols) - 1)])
        e.to_mesh_clear()
    me = bpy.data.meshes.new("View")
    me.from_pydata(vs, [], fs)
    a = me.color_attributes.new("Color", "FLOAT_COLOR", "CORNER")
    for f, c in zip(me.polygons, cs):
        for i in f.loop_indices:
            a.data[i].color = c
    o = bpy.data.objects.new("View", me)
    bpy.context.scene.collection.objects.link(o)
    return o


def flat(o):
    return o.dimensions.z < .03 * max(o.dimensions.x, o.dimensions.y, .001)


def bounds():
    all_ = [o for o in bpy.context.scene.objects if o.type in ("MESH", "CURVE", "FONT", "SURFACE", "META") and not o.hide_render]
    pts = [o.matrix_world @ Vector(c) for o in ([o for o in all_ if not flat(o)] or all_) for c in o.bound_box]  # the ground does not decide how near the camera is
    if not pts:
        return None
    return Vector([min(p[i] for p in pts) for i in range(3)]), Vector([max(p[i] for p in pts) for i in range(3)])


def main():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    src = Path(script).read_text("utf8")
    exec(compile(src, Path(script).name, "exec"), {"__name__": "__main__", "bpy": bpy, "math": math, "Vector": Vector, **WORDS})
    s = bpy.context.scene
    bpy.context.view_layer.update()
    b = bounds()
    if not b:
        raise RuntimeError("The script made no visible object.")
    mid, size = (b[0] + b[1]) / 2, max((b[1] - b[0]).length, .1)
    auto = []
    if not s.camera:
        cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
        s.collection.objects.link(cam)
        cam.location = mid + Vector((.7, -1, .42)).normalized() * size * 1.75
        cam.rotation_euler = (mid - cam.location).to_track_quat("-Z", "Y").to_euler()
        cam.data.clip_end = size * 20
        s.camera = cam
        auto.append("camera")
    if not any(o.type == "LIGHT" for o in s.objects):
        sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
        s.collection.objects.link(sun)
        sun.data.energy, sun.data.angle = 3, .1
        sun.rotation_euler = (math.radians(50), math.radians(10), math.radians(35))
        auto.append("sunlight")
    if not getattr(sky, "done", False) and "bpy.data.worlds" not in src and ".world" not in src:
        sky()
        auto.append("sky")
    r = s.render
    r.engine, r.resolution_x, r.resolution_y, r.resolution_percentage = "CYCLES", 960, 600, 100
    s.cycles.device, s.cycles.samples, s.cycles.use_denoising = "CPU", 24, True  # the graphics card belongs to the model that is working
    r.image_settings.file_format, r.filepath = "PNG", str(out / f"{name}.png")
    bpy.ops.wm.save_as_mainfile(filepath=str(out / f"{name}.blend"), compress=True)
    bpy.ops.export_scene.gltf(filepath=str(out / f"{name}.glb"), export_format="GLB", export_apply=True, export_cameras=False, export_lights=False)
    bpy.ops.render.render(write_still=True)
    v = merged([o for o in s.objects if o.type in ("MESH", "CURVE", "FONT", "SURFACE", "META") and not o.hide_render and max(o.dimensions) < size * 4])
    bpy.ops.object.select_all(action="DESELECT")
    v.select_set(True)
    bpy.context.view_layer.objects.active = v
    bpy.ops.export_scene.gltf(filepath=str(out / f"{name}.view.glb"), export_format="GLB", use_selection=True, export_materials="NONE", export_vertex_color="ACTIVE", export_all_vertex_colors=True, export_active_vertex_color_when_no_material=True)
    bpy.data.objects.remove(v)
    shown = [o for o in s.objects if o.type not in ("CAMERA", "LIGHT", "EMPTY")]
    say.update(ok=True, objects=len(shown), names=[o.name for o in shown][:40], size=[round(x, 2) for x in (b[1] - b[0])], low=round(b[0].z, 2), added=auto)


try:
    main()
except BaseException as e:
    tb = [f for f in traceback.extract_tb(e.__traceback__) if f.filename == Path(script).name]
    lines = Path(script).read_text("utf8").splitlines() if Path(script).exists() else []
    n = tb[-1].lineno if tb else getattr(e, "lineno", None)
    say.update(error=f"{type(e).__name__}: {e}", line=n, code=lines[n - 1].strip()[:200] if n and n <= len(lines) else "")
print("VOSA-SCENE " + json.dumps(say), flush=True)
