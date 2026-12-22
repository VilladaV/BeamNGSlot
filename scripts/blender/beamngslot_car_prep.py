# ##### BEGIN LICENSE BLOCK #####
# MIT License — Copyright (c) 2026 VilladaV (BeamNGSlot)
# ##### END LICENSE BLOCK #####

"""
BeamNGSlot Car Preparation Pipeline for Blender 4.2+ / 5.x.

Funciona de dos maneras:
1. Como Add-on de Blender (Panel lateral N -> "BeamNGSlot") para preparar vehículos
   exportados desde BeamNG.drive, ajustar bisagras con precisión y exportar a GarageData/cars/.
2. Como script CLI headless:
   blender --background --python scripts/blender/beamngslot_car_prep.py -- \
       --input ruta/al/carro.glb \
       --output GarageData/cars/mi_carro.glb \
       --max-tex 2048
"""

bl_info = {
    "name": "BeamNGSlot Car Prep",
    "author": "VilladaV",
    "version": (0, 3, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > BeamNGSlot",
    "description": "Normaliza vehículos .glb de BeamNG para carga dinámica en Unreal Engine 5.9 (glTFRuntime)",
    "category": "Import-Export",
}

import argparse
import json
import math
import os
import re
import struct
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector


# ---------------------------------------------------------------------------
# Convenciones de nombres (sincronizadas con README.md y docs/ARCHITECTURE.md)
# ---------------------------------------------------------------------------

INTERACTABLE_TAGS = ("DOOR_FL", "DOOR_FR", "DOOR_RL", "DOOR_RR", "HOOD", "TRUNK")

PART_PATTERNS = [
    ("DOOR_FL", [r"door.*_fl\b", r"door.*front.*l\b", r"door_fl", r"frontdoor.*l\b", r"door_l\b", r"door_left"]),
    ("DOOR_FR", [r"door.*_fr\b", r"door.*front.*r\b", r"door_fr", r"frontdoor.*r\b", r"door_r\b", r"door_right"]),
    ("DOOR_RL", [r"door.*_rl\b", r"door.*rear.*l\b", r"door_rl", r"reardoor.*l\b"]),
    ("DOOR_RR", [r"door.*_rr\b", r"door.*rear.*r\b", r"door_rr", r"reardoor.*r\b"]),
    ("HOOD", [r"\bhood\b", r"_hood\b", r"_hood\.", r"hood_", r"\bbonnet\b", r"frunk"]),
    ("TRUNK", [r"\btrunk\b", r"_trunk\b", r"trunk_", r"tailgate\b", r"_tailgate\b", r"hatch\b", r"\bboot\b"]),
]

SUBPART_PATTERNS = {
    "DOOR_FL": [r"doorglass.*_fl", r"door_fl_", r"doortrim.*_fl", r"doorpanel.*_fl", r"doorhandle.*_fl", r"mirror.*_l\b", r"mirror_l_", r"mirror_signal.*_l"],
    "DOOR_FR": [r"doorglass.*_fr", r"door_fr_", r"doortrim.*_fr", r"doorpanel.*_fr", r"doorhandle.*_fr", r"mirror.*_r\b", r"mirror_r_", r"mirror_signal.*_r"],
    "DOOR_RL": [r"doorglass.*_rl", r"door_rl_", r"doortrim.*_rl", r"doorpanel.*_rl", r"doorhandle.*_rl"],
    "DOOR_RR": [r"doorglass.*_rr", r"door_rr_", r"doortrim.*_rr", r"doorpanel.*_rr", r"doorhandle.*_rr"],
    "HOOD": [r"_hood_", r"hood_"],
    "TRUNK": [
        r"tailgateglass", r"tailgate_", r"trunkglass", r"trunk_", r"hatchglass", r"hatch_",
        r"wiper_r\b", r"wiper_rear", r"licenseplate_r", r"lettering",
    ],
}

# Mallas pequeñas candidatas a emparentarse espacialmente si están pegadas a una puerta/capó/baúl
SPATIAL_ATTACHMENT_HINTS = (
    "letter", "logo", "badge", "emblem", "wiper", "plate", "handle", "trim",
    "chmsl", "spoiler", "camera", "latch", "script",
)

EXCLUDE_FROM_MAIN_PART = (
    "glass", "window", "mirror", "handle", "panel", "interior", "trim",
    "hinge", "latch", "badge", "logo", "letter", "light", "chmsl",
    "card", "speaker", "wiper", "plate",
)

GARBAGE_NODE_PATTERNS = (
    r"_dmg\b", r"_dmg\.", r"\bdmg_", r"\bhotw_", r"\binvis\b",
    r"glass_invisible", r"\bdummy\b", r"driver_prop", r"stig",
)

GARBAGE_MATERIAL_NAMES = ("invis", "glass_invisible", "hotw_anchor", "null")

SECONDARY_TEX_HINTS = ("_r", "_m", "_cc", "_ao", "_b", "_p", "_n", ".normal", "rough", "metal", "spec", "occ")


# ---------------------------------------------------------------------------
# Lectura de metadatos nativos de BeamNG (extras.bngMaterial en el .glb)
# ---------------------------------------------------------------------------

def read_beamng_material_extras(glb_path):
    """
    BeamNG incrusta en el glTF `extras.bngMaterial` con el color exacto de pintura del rol
    (`instanceColor`), `instanceDiffuse`, `clearCoatFactor` y `translucent`.
    """
    result = {}
    if not glb_path or not Path(glb_path).exists():
        return result
    try:
        with open(glb_path, "rb") as f:
            magic, _ver, _total = struct.unpack("<4sII", f.read(12))
            if magic != b"glTF":
                return result
            chunk_len, chunk_type = struct.unpack("<I4s", f.read(8))
            if chunk_type != b"JSON":
                return result
            data = json.loads(f.read(chunk_len).decode("utf-8"))
        for mat in data.get("materials", []):
            name = mat.get("name", "")
            bng = mat.get("extras", {}).get("bngMaterial")
            if name and isinstance(bng, dict):
                result[name] = bng
    except Exception as exc:
        print(f"[BeamNGSlot] Aviso leyendo extras.bngMaterial: {exc}")
    return result


# ---------------------------------------------------------------------------
# Utilidades de escena y geometría
# ---------------------------------------------------------------------------

def get_mesh_objects():
    return [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]


def remove_non_vehicle_helpers(strip_dmg_and_driver=True):
    """Elimina cámaras, luces, mallas invisibles, variantes _dmg y props del conductor."""
    removed = []
    for obj in list(bpy.context.scene.objects):
        should_remove = False

        if obj.type in {"CAMERA", "LIGHT"}:
            should_remove = True
        elif strip_dmg_and_driver:
            lname = obj.name.lower()
            if any(re.search(pat, lname) for pat in GARBAGE_NODE_PATTERNS):
                should_remove = True
            elif obj.type == "MESH" and obj.data and len(obj.data.materials) > 0:
                mat_names = [m.name.lower() for m in obj.data.materials if m]
                if mat_names and all(any(g in mn for g in GARBAGE_MATERIAL_NAMES) for mn in mat_names):
                    should_remove = True

        if should_remove:
            removed.append(obj.name)
            bpy.data.objects.remove(obj, do_unlink=True)

    return removed


def compute_world_bounds(objects):
    """Calcula bounding box global (min_vec, max_vec) a partir de las esquinas del bound_box."""
    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    has_data = False

    for obj in objects:
        if obj.type != "MESH" or not obj.data or len(obj.data.vertices) == 0:
            continue
        has_data = True
        mat = obj.matrix_world
        for corner in obj.bound_box:
            pt = mat @ Vector(corner)
            min_x = min(min_x, pt.x)
            min_y = min(min_y, pt.y)
            min_z = min(min_z, pt.z)
            max_x = max(max_x, pt.x)
            max_y = max(max_y, pt.y)
            max_z = max(max_z, pt.z)

    if not has_data:
        return Vector((0, 0, 0)), Vector((0, 0, 0))
    return Vector((min_x, min_y, min_z)), Vector((max_x, max_y, max_z))


def ensure_vehicle_root():
    """Crea o recupera el Empty raíz VEHICLE_ROOT con rotación identidad."""
    root = bpy.data.objects.get("VEHICLE_ROOT")
    if root is None:
        root = bpy.data.objects.new("VEHICLE_ROOT", None)
        root.empty_display_type = "ARROWS"
        root.empty_display_size = 0.75
        bpy.context.scene.collection.objects.link(root)

    top_level = [
        obj for obj in bpy.context.scene.objects
        if obj != root and obj.parent is None and obj.type in {"MESH", "EMPTY", "ARMATURE"}
    ]
    for obj in top_level:
        world_mat = obj.matrix_world.copy()
        obj.parent = root
        obj.matrix_parent_inverse = root.matrix_world.inverted()
        obj.matrix_world = world_mat

    return root


def bake_world_rotation_and_offset(rotate_z_deg, offset_vec):
    """
    Aplica una rotación Z y traslación directamente en los vértices de cada malla y resetea
    las transformaciones de los contenedores/raíz a Identidad (0,0,0).
    Esto garantiza que en Unreal los ejes locales de TODAS las puertas, capó y baúl coincidan
    con +X Forward / +Y Right / +Z Up (evitando que capó/baúl abran invertidos).
    """
    rot_mat = Euler((0.0, 0.0, math.radians(rotate_z_deg)), "XYZ").to_matrix().to_4x4()
    xform = Matrix.Translation(offset_vec) @ rot_mat

    # Desemparentar temporalmente guardando matrices de mundo, transformar mallas, reemparentar a raíz limpia
    meshes = get_mesh_objects()
    root = bpy.data.objects.get("VEHICLE_ROOT")
    if root is None:
        root = bpy.data.objects.new("VEHICLE_ROOT", None)
        root.empty_display_type = "ARROWS"
        bpy.context.scene.collection.objects.link(root)

    # Primero capturar matrices de mundo finales para cada malla
    world_mats = {obj: xform @ obj.matrix_world.copy() for obj in meshes}

    # Borrar empties intermedios innecesarios excepto VEHICLE_ROOT y SEAT_DRIVER
    for obj in list(bpy.context.scene.objects):
        if obj.type == "EMPTY" and obj.name not in ("VEHICLE_ROOT", "SEAT_DRIVER"):
            bpy.data.objects.remove(obj, do_unlink=True)

    root.matrix_world = Matrix.Identity(4)

    for obj in meshes:
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        obj.parent = root
        obj.matrix_parent_inverse = Matrix.Identity(4)
        obj.matrix_world = Matrix.Identity(4)
        # Hornear la transformación completa directamente en los vértices (origen en 0,0,0, rotación 0,0,0)
        obj.data.transform(world_mats[obj])
        obj.data.update()

    bpy.context.view_layer.update()
    return root


def compute_auto_forward_rotation_deg(tagged_objects):
    """Detecta qué rotación Z (múltiplo de 90°) alinea el frente del vehículo con +Y en Blender."""
    hood = tagged_objects.get("HOOD")
    trunk = tagged_objects.get("TRUNK")
    door_fl = tagged_objects.get("DOOR_FL")
    door_fr = tagged_objects.get("DOOR_FR")

    forward_vec = None
    if hood and trunk:
        h_min, h_max = compute_world_bounds([hood])
        t_min, t_max = compute_world_bounds([trunk])
        forward_vec = ((h_min + h_max) * 0.5) - ((t_min + t_max) * 0.5)
    elif door_fl and door_fr:
        fl_min, fl_max = compute_world_bounds([door_fl])
        fr_min, fr_max = compute_world_bounds([door_fr])
        right_vec = ((fr_min + fr_max) * 0.5) - ((fl_min + fl_max) * 0.5)
        forward_vec = Vector((-right_vec.y, right_vec.x, 0.0))

    if forward_vec is None or forward_vec.xy.length < 0.05:
        return 0.0

    target_angle = math.atan2(forward_vec.y, forward_vec.x)
    desired_angle = math.pi * 0.5  # +Y = +X Forward en Unreal
    delta_deg = math.degrees(desired_angle - target_angle)
    snapped_deg = round(delta_deg / 90.0) * 90.0
    return snapped_deg if abs(snapped_deg) >= 45.0 else 0.0


def optimize_textures(max_size=2048, secondary_max_size=1024):
    """Reescala imágenes grandes (incluyendo imágenes empaquetadas en el .glb) para ahorrar VRAM."""
    resized = []
    if max_size <= 0:
        return resized

    for img in bpy.data.images:
        if img.source not in {"FILE", "GENERATED"}:
            continue
        try:
            # Forzar carga de dimensiones para imágenes empaquetadas desde glTF
            w, h = img.size[0], img.size[1]
            if w <= 0 or h <= 0:
                img.pack()
                w, h = img.size[0], img.size[1]
            if w <= 0 or h <= 0:
                continue
        except Exception:
            continue

        lname = img.name.lower()
        is_secondary = any(lname.endswith(hint) or (hint + ".") in lname for hint in SECONDARY_TEX_HINTS)
        limit = min(max_size, secondary_max_size) if (is_secondary and secondary_max_size > 0) else max_size

        largest = max(w, h)
        if largest > limit:
            scale = limit / float(largest)
            new_w = max(16, int(round(w * scale)))
            new_h = max(16, int(round(h * scale)))
            try:
                img.scale(new_w, new_h)
                img.pack()
                resized.append((img.name, (w, h), (new_w, new_h)))
            except Exception as exc:
                print(f"[BeamNGSlot] Aviso reescalando {img.name}: {exc}")
    return resized


def _set_bsdf_input(bsdf, names, value, force_unlink=False):
    for name in names:
        sock = bsdf.inputs.get(name)
        if sock is None:
            continue
        if sock.is_linked:
            if not force_unlink:
                return False
            for link in list(sock.links):
                bsdf.id_data.links.remove(link)
        sock.default_value = value
        return True
    return False


def tune_pbr_materials(bng_extras=None):
    """
    Aplica los metadatos reales de BeamNG (`extras.bngMaterial`: color exacto de pintura
    `instanceColor`, Clear Coat, vidrios translúcidos) y corrige materiales sin mapa difuso
    (cueros, plásticos negros, cromo) preservando TODAS las texturas y normal maps reales.
    """
    bng_extras = bng_extras or {}
    report = {"paint": [], "glass": [], "chrome": [], "dark_interior": [], "preserved": []}

    for mat in bpy.data.materials:
        if not mat or not mat.use_nodes or not mat.node_tree:
            continue
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is None:
            continue

        lower_name = mat.name.lower()
        base_sock = bsdf.inputs.get("Base Color")
        has_base_tex = bool(base_sock and base_sock.is_linked)

        # Buscar metadata exacta de BeamNG (tolerando sufijos .001 de Blender)
        clean_mat_key = re.sub(r"\.\d{3}$", "", mat.name)
        bng = bng_extras.get(mat.name) or bng_extras.get(clean_mat_key) or {}

        # 1. Pintura automotriz real con color del rol (instanceColor + Clear Coat)
        inst_diff = bng.get("instanceDiffuse", [])
        uses_instance_paint = (isinstance(inst_diff, list) and any(inst_diff)) or ("paint" in lower_name or "carpaint" in lower_name)
        if uses_instance_paint and not any(ex in lower_name for ex in ("invis", "dmg", "glass")):
            ic = bng.get("instanceColor", [0.92, 0.93, 0.94, 1.0])
            # BeamNG almacena instanceColor en espacio sRGB [0..1]; limitar a [0..1]
            paint_rgba = (
                max(0.0, min(1.0, float(ic[0]))),
                max(0.0, min(1.0, float(ic[1]))),
                max(0.0, min(1.0, float(ic[2]))),
                1.0,
            )
            # Desconectar base map oscuro si la capa 2 usa instanceDiffuse para que luzca el color real del auto
            _set_bsdf_input(bsdf, ("Base Color",), paint_rgba, force_unlink=True)
            _set_bsdf_input(bsdf, ("Metallic",), 0.18, force_unlink=True)
            _set_bsdf_input(bsdf, ("Roughness",), 0.14, force_unlink=True)
            _set_bsdf_input(bsdf, ("Coat Weight", "Clearcoat"), 1.0, force_unlink=True)
            _set_bsdf_input(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.03, force_unlink=True)
            report["paint"].append((mat.name, tuple(round(v, 3) for v in paint_rgba[:3])))
            continue

        # 2. Vidrios translúcidos (sin tocar mallas de farolas que tengan textura lights_b)
        is_glass = ("glass" in lower_name or "window" in lower_name or "windshield" in lower_name) and not any(ex in lower_name for ex in ("invis", "dmg"))
        if is_glass:
            _set_bsdf_input(bsdf, ("Base Color",), (0.025, 0.035, 0.04, 1.0), force_unlink=True)
            _set_bsdf_input(bsdf, ("Metallic",), 0.0, force_unlink=True)
            _set_bsdf_input(bsdf, ("Roughness",), 0.03, force_unlink=True)
            _set_bsdf_input(bsdf, ("Alpha",), 0.28, force_unlink=True)
            _set_bsdf_input(bsdf, ("Coat Weight", "Clearcoat"), 0.8, force_unlink=True)
            if hasattr(mat, "blend_method"):
                mat.blend_method = "BLEND"
            report["glass"].append(mat.name)
            continue

        # 3. Cromo / espejo sin textura
        if any(k in lower_name for k in ("chrome", "mirror")) and not has_base_tex:
            _set_bsdf_input(bsdf, ("Base Color",), (0.90, 0.92, 0.94, 1.0))
            _set_bsdf_input(bsdf, ("Metallic",), 1.0, force_unlink=True)
            _set_bsdf_input(bsdf, ("Roughness",), 0.06, force_unlink=True)
            report["chrome"].append(mat.name)
            continue

        # 3.5 Rines/llantas oscuros con mapa AO blanco (mods como zL_wheels_*_black usan textura _AO blanca sin baseColorFactor)
        base_img_name = ""
        if has_base_tex:
            from_node = base_sock.links[0].from_node
            if from_node and getattr(from_node, "type", "") == "TEX_IMAGE" and getattr(from_node, "image", None):
                base_img_name = from_node.image.name.lower()

        is_black_ao_wheel = (
            ("black" in lower_name)
            and any(k in lower_name for k in ("wheel", "rim", "forged", "janta", "alloy", "brake", "caliper"))
            and (not has_base_tex or any(h in base_img_name for h in ("_ao", "ao.", "null", "white")))
        )
        if is_black_ao_wheel:
            if has_base_tex:
                # Multiplicar el mapa AO por negro satinado forjado para conservar sombras en los radios
                orig_link = base_sock.links[0]
                src_socket = orig_link.from_socket
                nt = mat.node_tree
                nt.links.remove(orig_link)
                mix_node = nt.nodes.new("ShaderNodeMix")
                mix_node.data_type = "RGBA"
                mix_node.blend_type = "MULTIPLY"
                mix_node.inputs["Factor"].default_value = 1.0
                # En Blender 4/5 ShaderNodeMix RGBA usa entradas A (idx 6) y B (idx 7) -> Result (idx 2)
                mix_node.inputs[7].default_value = (0.022, 0.024, 0.028, 1.0)
                nt.links.new(src_socket, mix_node.inputs[6])
                nt.links.new(mix_node.outputs[2], base_sock)
            else:
                _set_bsdf_input(bsdf, ("Base Color",), (0.022, 0.024, 0.028, 1.0), force_unlink=True)
            _set_bsdf_input(bsdf, ("Metallic",), 0.85, force_unlink=True)
            _set_bsdf_input(bsdf, ("Roughness",), 0.22, force_unlink=True)
            _set_bsdf_input(bsdf, ("Coat Weight", "Clearcoat"), 0.55, force_unlink=True)
            _set_bsdf_input(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.06, force_unlink=True)
            report["dark_interior"].append(f"{mat.name} (satin_black_wheel)")
            continue

        # 4. Materiales interiores / trim oscuros sin textura base (en BeamNG vienen sin baseColorMap -> blanco por defecto)
        if not has_base_tex:
            if "glossy_black" in lower_name or "piano" in lower_name:
                _set_bsdf_input(bsdf, ("Base Color",), (0.015, 0.015, 0.02, 1.0))
                _set_bsdf_input(bsdf, ("Roughness",), 0.08, force_unlink=True)
                _set_bsdf_input(bsdf, ("Metallic",), 0.05, force_unlink=True)
                report["dark_interior"].append(mat.name)
                continue
            if any(k in lower_name for k in ("black", "carpet", "belt", "abs", "rubber", "tire")):
                _set_bsdf_input(bsdf, ("Base Color",), (0.025, 0.025, 0.028, 1.0))
                _set_bsdf_input(bsdf, ("Roughness",), 0.72, force_unlink=True)
                _set_bsdf_input(bsdf, ("Metallic",), 0.0, force_unlink=True)
                report["dark_interior"].append(mat.name)
                continue
            if any(k in lower_name for k in ("leather", "steer", "dash", "plastic", "perf")):
                # Cuero/plástico automotriz oscuro elegante preservando su normal map real
                _set_bsdf_input(bsdf, ("Base Color",), (0.055, 0.052, 0.052, 1.0))
                _set_bsdf_input(bsdf, ("Roughness",), 0.48, force_unlink=True)
                _set_bsdf_input(bsdf, ("Metallic",), 0.0, force_unlink=True)
                report["dark_interior"].append(mat.name)
                continue
            if "red" in lower_name:
                _set_bsdf_input(bsdf, ("Base Color",), (0.55, 0.02, 0.02, 1.0))
                _set_bsdf_input(bsdf, ("Roughness",), 0.25, force_unlink=True)
                report["dark_interior"].append(mat.name)
                continue

        # 5. Todos los demás materiales CON textura (llantas, farolas, logos, madera, rines) se conservan intactos
        report["preserved"].append(mat.name)

    return report


def reparent_keep_transform(child, new_parent):
    """Emparenta child bajo new_parent preservando exactamente su transformación global."""
    if child == new_parent or child.parent == new_parent:
        return
    anc = new_parent
    while anc is not None:
        if anc == child:
            return
        anc = anc.parent

    world_mat = child.matrix_world.copy()
    child.parent = new_parent
    child.matrix_parent_inverse = new_parent.matrix_world.inverted()
    child.matrix_world = world_mat


def set_origin_to_world_point(obj, world_point):
    """Mueve el origen (pivote) de un objeto MESH al punto global indicado sin mover geometría ni hijos."""
    if obj.type != "MESH" or not obj.data:
        return False

    child_world_mats = {child: child.matrix_world.copy() for child in obj.children}

    if obj.data.users > 1:
        obj.data = obj.data.copy()

    inv_mat = obj.matrix_world.inverted()
    local_delta = inv_mat @ Vector(world_point)
    obj.data.transform(Matrix.Translation(-local_delta))
    obj.data.update()

    new_mat = obj.matrix_world.copy()
    new_mat.translation = Vector(world_point)
    obj.matrix_world = new_mat
    bpy.context.view_layer.update()

    for child, wmat in child_world_mats.items():
        child.matrix_parent_inverse = obj.matrix_world.inverted()
        child.matrix_world = wmat

    bpy.context.view_layer.update()
    return True


def _point_to_box_distance(pt, bmin, bmax):
    dx = max(bmin.x - pt.x, 0.0, pt.x - bmax.x)
    dy = max(bmin.y - pt.y, 0.0, pt.y - bmax.y)
    dz = max(bmin.z - pt.z, 0.0, pt.z - bmax.z)
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def detect_tag_and_group_parts():
    """
    1. Detecta paneles principales (DOOR_FL, DOOR_FR, DOOR_RL, DOOR_RR, HOOD, TRUNK).
    2. Emparenta subpiezas por nombre (doorglass, mirrors, trim, tailgate glass/CHMSL, wiper_R, lettering).
    3. Emparenta espacialmente logos, emblemas, placas y limpiaparabrisas pequeños cuya caja quede
       pegada (<= 16 cm) al portón trasero, capó o puertas para que NADA quede flotando al abrir.
    """
    meshes = get_mesh_objects()
    tagged_objects = {}

    for tag, patterns in PART_PATTERNS:
        existing = [m for m in meshes if m.name == tag or m.name.startswith(f"{tag}_")]
        if existing:
            tagged_objects[tag] = existing[0]
            continue

        candidates = []
        for obj in meshes:
            lname = obj.name.lower()
            if any(ex in lname for ex in EXCLUDE_FROM_MAIN_PART):
                continue
            if any(re.search(pat, lname) for pat in patterns):
                bmin, bmax = compute_world_bounds([obj])
                dims = bmax - bmin
                area_proxy = dims.x * dims.y + dims.y * dims.z + dims.x * dims.z
                candidates.append((area_proxy, obj))

        if candidates:
            candidates.sort(key=lambda item: item[0], reverse=True)
            best_obj = candidates[0][1]
            if not best_obj.name.startswith(tag):
                best_obj.name = f"{tag}_{best_obj.name}"
            tagged_objects[tag] = best_obj

    parented_count = 0
    main_set = set(tagged_objects.values())
    already_grouped = set(main_set)

    # Paso 1: Emparentamiento por patrones de nombre
    for tag, parent_obj in tagged_objects.items():
        sub_pats = SUBPART_PATTERNS.get(tag, [])
        if not sub_pats:
            continue
        for obj in meshes:
            if obj in already_grouped:
                continue
            lname = obj.name.lower()
            if any(re.search(pat, lname) for pat in sub_pats):
                reparent_keep_transform(obj, parent_obj)
                already_grouped.add(obj)
                parented_count += 1

    # Paso 2: Emparentamiento espacial para logos, placas, emblemas y accesorios pegados a TRUNK/HOOD/DOORS
    part_bounds = {tag: compute_world_bounds([obj]) for tag, obj in tagged_objects.items()}
    for obj in meshes:
        if obj in already_grouped:
            continue
        lname = obj.name.lower()
        if not any(h in lname for h in SPATIAL_ATTACHMENT_HINTS):
            continue
        # Ignorar logos de ruedas / llantas y limpiaparabrisas delanteros fijos al torpedo
        if any(skip in lname for skip in ("wheel", "rim", "tire", "steer", "stalk", "wipers_f", "wiper_f", "plate_f")):
            continue

        omin, omax = compute_world_bounds([obj])
        osize = omax - omin
        # Solo piezas pequeñas/medianas (emblemas, placas, limpiaparabrisas, molduras)
        if max(osize.x, osize.y, osize.z) > 1.35:
            continue
        ocenter = (omin + omax) * 0.5

        best_tag = None
        best_dist = 0.18  # 18 cm máximo
        for tag, (pmin, pmax) in part_bounds.items():
            d = _point_to_box_distance(ocenter, pmin, pmax)
            if d < best_dist:
                best_dist = d
                best_tag = tag

        if best_tag is not None:
            reparent_keep_transform(obj, tagged_objects[best_tag])
            already_grouped.add(obj)
            parented_count += 1

    return tagged_objects, parented_count


def apply_auto_hinge_pivots(tagged_objects):
    """
    Calcula pivotes de bisagra en el borde físico de cada parte articulada
    (con ejes ya horneados a Identidad: +Y Forward, +X Right, +Z Up).
    """
    pivots = {}
    for tag, obj in tagged_objects.items():
        if obj.type != "MESH" or not obj.data or len(obj.data.vertices) == 0:
            continue

        bmin, bmax = compute_world_bounds([obj])
        center = (bmin + bmax) * 0.5

        if tag in ("DOOR_FL", "DOOR_RL"):
            hinge = Vector((bmin.x + 0.02, bmax.y - 0.04, center.z))
        elif tag in ("DOOR_FR", "DOOR_RR"):
            hinge = Vector((bmax.x - 0.02, bmax.y - 0.04, center.z))
        elif tag == "HOOD":
            hinge = Vector((center.x, bmin.y + 0.04, bmax.z - 0.02))
        elif tag == "TRUNK":
            hinge = Vector((center.x, bmax.y - 0.04, bmax.z - 0.02))
        else:
            continue

        set_origin_to_world_point(obj, hinge)
        pivots[tag] = tuple(round(v, 3) for v in hinge)

    return pivots


def ensure_driver_seat_anchor():
    """Ubica SEAT_DRIVER a la altura de los ojos sobre el asiento del conductor mirando hacia +Y."""
    existing = bpy.data.objects.get("SEAT_DRIVER")
    if existing is not None:
        bpy.data.objects.remove(existing, do_unlink=True)

    root = ensure_vehicle_root()
    meshes = get_mesh_objects()

    seat_mesh = None
    for obj in meshes:
        lname = obj.name.lower()
        if any(k in lname for k in ("seat_fl", "seat_l", "driver_seat")):
            seat_mesh = obj
            break

    if seat_mesh is not None:
        smin, smax = compute_world_bounds([seat_mesh])
        scenter = (smin + smax) * 0.5
        seat_pos = Vector((scenter.x, scenter.y - 0.04, smax.z - 0.10))
    else:
        bmin, bmax = compute_world_bounds(meshes)
        size = bmax - bmin
        center = (bmin + bmax) * 0.5
        seat_pos = Vector((center.x - size.x * 0.22, center.y - size.y * 0.05, bmin.z + size.z * 0.64))

    seat = bpy.data.objects.new("SEAT_DRIVER", None)
    seat.empty_display_type = "CONE"
    seat.empty_display_size = 0.22
    bpy.context.scene.collection.objects.link(seat)
    seat.parent = root
    seat.matrix_parent_inverse = Matrix.Identity(4)
    seat.matrix_world = Matrix.Translation(seat_pos)
    return seat


def export_showroom_glb(filepath, use_jpeg=True):
    """Exporta el .glb optimizado preservando todas las texturas, normal maps y Clear Coat."""
    out_path = Path(filepath)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    export_kwargs = {
        "filepath": str(out_path),
        "export_format": "GLB",
        "use_selection": False,
        "export_yup": True,
        "export_apply": True,
        "export_texcoords": True,
        "export_normals": True,
        "export_tangents": True,
        "export_materials": "EXPORT",
        "export_cameras": False,
        "export_lights": False,
        "export_animations": False,
    }
    if use_jpeg:
        # "AUTO" usa JPEG para texturas opacas y mantiene PNG solo cuando hay canal alfa real
        export_kwargs["export_image_format"] = "AUTO"
        export_kwargs["export_image_quality"] = 88

    try:
        bpy.ops.export_scene.gltf(**export_kwargs)
    except TypeError:
        export_kwargs.pop("export_image_quality", None)
        export_kwargs.pop("export_image_format", None)
        bpy.ops.export_scene.gltf(**export_kwargs)

    return str(out_path)


def harmonize_uv_layers(objects):
    """Uniforma nombres de canales UV antes de fusionar mallas para no perder nunca las texturas."""
    for obj in objects:
        if obj.type != "MESH" or not obj.data:
            continue
        uv_layers = obj.data.uv_layers
        for idx, layer in enumerate(uv_layers):
            layer.name = "UVMap" if idx == 0 else f"UVMap_{idx}"


def join_mesh_list(objects, target_name):
    """Fusiona una lista de mallas en 1 sola malla multi-material preservando UVs, normales y materiales."""
    valid = [o for o in objects if o and o.type == "MESH" and o.data and len(o.data.vertices) > 0]
    if not valid:
        return None
    if len(valid) == 1:
        valid[0].name = target_name
        return valid[0]

    harmonize_uv_layers(valid)

    # Deseleccionar todo y seleccionar solo el grupo a fusionar
    bpy.ops.object.select_all(action="DESELECT")
    active = valid[0]
    for obj in valid:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = active
    bpy.ops.object.join()
    active.name = target_name
    return active


def merge_into_optimized_parts(root, tagged_objects):
    """
    Optimización crítica de rendimiento para Unreal Engine:
    - Fusiona cada puerta/capó/baúl junto con TODAS sus subpiezas hijas (vidrios, espejos,
      emblemas, cromados, placa trasera, limpiaparabrisas) en 1 sola malla multi-material.
    - Fusiona todo el resto del chasis fijo (carrocería, interior, motor, llantas, rines,
      suspensión, farolas) en 1 sola malla multi-material `VEHICLE_BODY`.
    Reduce un vehículo típico de BeamNG de ~170 Draw Calls a solo 7 Draw Calls (~25x más rápido).
    """
    def collect_subtree_meshes(obj):
        out = []
        if obj.type == "MESH":
            out.append(obj)
        for ch in list(obj.children):
            out.extend(collect_subtree_meshes(ch))
        return out

    merged_parts = {}
    used_in_parts = set()

    for tag, main_obj in list(tagged_objects.items()):
        if not main_obj or main_obj.name not in bpy.data.objects:
            continue
        group = collect_subtree_meshes(main_obj)
        if not group:
            continue
        for g in group:
            used_in_parts.add(g)
        merged = join_mesh_list(group, tag)
        if merged:
            reparent_keep_transform(merged, root)
            merged_parts[tag] = merged

    # Todas las mallas restantes (fijas) se fusionan en VEHICLE_BODY
    static_meshes = [m for m in get_mesh_objects() if m not in used_in_parts and m not in merged_parts.values()]
    body_obj = join_mesh_list(static_meshes, "VEHICLE_BODY")
    if body_obj:
        reparent_keep_transform(body_obj, root)

    bpy.context.view_layer.update()
    return merged_parts, body_obj


def run_full_pipeline(
    max_tex_size=2048,
    secondary_tex_size=1024,
    rotate_z_deg=0.0,
    auto_orient=True,
    auto_hinges=True,
    strip_dmg_and_driver=True,
    merge_parts=True,
    source_glb_path=None,
):
    bng_extras = read_beamng_material_extras(source_glb_path)
    removed = remove_non_vehicle_helpers(strip_dmg_and_driver=strip_dmg_and_driver)

    # Detectar primero los paneles principales para conocer orientación antes de hornear
    pre_tagged, _ = detect_tag_and_group_parts()
    auto_rot = 0.0
    if auto_orient and abs(rotate_z_deg) < 1e-4:
        auto_rot = compute_auto_forward_rotation_deg(pre_tagged)
    total_rot = auto_rot + rotate_z_deg

    # Calcular desplazamiento tras la rotación para centrar X/Y y apoyar Z=0 exactamente
    meshes = get_mesh_objects()
    rot_mat = Euler((0.0, 0.0, math.radians(total_rot)), "XYZ").to_matrix().to_4x4()
    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    for obj in meshes:
        if not obj.data or len(obj.data.vertices) == 0:
            continue
        m = rot_mat @ obj.matrix_world
        for corner in obj.bound_box:
            pt = m @ Vector(corner)
            min_x = min(min_x, pt.x)
            min_y = min(min_y, pt.y)
            min_z = min(min_z, pt.z)
            max_x = max(max_x, pt.x)
            max_y = max(max_y, pt.y)
            max_z = max(max_z, pt.z)

    offset = Vector((-(min_x + max_x) * 0.5, -(min_y + max_y) * 0.5, -min_z)) if min_x < float("inf") else Vector((0, 0, 0))

    # Hornear rotación y posición a ejes identidad (+Y Forward, +X Right, +Z Up)
    root = bake_world_rotation_and_offset(total_rot, offset)

    # Ubicar SEAT_DRIVER antes de fusionar mallas (para leer la malla exacta xc90_seat_FL)
    seat = ensure_driver_seat_anchor()

    # Emparentar subpiezas (vidrios, espejos, logos, placa trasera, limpiaparabrisas)
    tagged_objects, parented_subparts = detect_tag_and_group_parts()

    # Fusionar a 7 mallas optimizadas (VEHICLE_BODY + 6 partes articuladas) -> ~25x menos Draw Calls en UE5
    if merge_parts:
        tagged_objects, _body = merge_into_optimized_parts(root, tagged_objects)

    # Calcular pivotes de bisagra sobre las mallas finales ya agrupadas
    hinges = apply_auto_hinge_pivots(tagged_objects) if auto_hinges else {}

    bmin_new, bmax_new = compute_world_bounds(get_mesh_objects())
    size = bmax_new - bmin_new
    norm_info = {
        "meshes": len(get_mesh_objects()),
        "size": (round(size.x, 3), round(size.y, 3), round(size.z, 3)),
        "min_z": round(bmin_new.z, 4),
    }

    resized_textures = optimize_textures(max_size=max_tex_size, secondary_max_size=secondary_tex_size)
    mat_report = tune_pbr_materials(bng_extras=bng_extras)

    return {
        "removed_helpers": len(removed),
        "auto_rotate_z": total_rot,
        "normalize": norm_info,
        "resized_textures": resized_textures,
        "materials": mat_report,
        "tagged_parts": {k: v.name for k, v in tagged_objects.items()},
        "parented_subparts": parented_subparts,
        "hinges": hinges,
        "seat": seat.name,
    }


# ---------------------------------------------------------------------------
# Interfaz de Add-on de Blender (Sidebar N -> BeamNGSlot)
# ---------------------------------------------------------------------------

class BEAMNGSLOT_PG_Settings(bpy.types.PropertyGroup):
    max_tex_size: bpy.props.IntProperty(name="Textura máx. (px)", default=2048, min=256, max=4096)
    secondary_tex_size: bpy.props.IntProperty(name="Mapas PBR máx. (px)", default=1024, min=256, max=2048)
    rotate_z_deg: bpy.props.FloatProperty(name="Rotación Z manual (°)", default=0.0, min=-180.0, max=180.0)
    strip_dmg_and_driver: bpy.props.BoolProperty(name="Limpiar _dmg / conductor / invis", default=True)
    auto_hinges: bpy.props.BoolProperty(name="Calcular bisagras automáticamente", default=True)
    export_dir: bpy.props.StringProperty(
        name="Carpeta GarageData/cars",
        subtype="DIR_PATH",
        default=str(Path(__file__).resolve().parents[2] / "GarageData" / "cars")
        if "__file__" in globals() and len(Path(__file__).resolve().parents) > 2
        else "",
    )
    export_name: bpy.props.StringProperty(name="Nombre archivo (.glb)", default="vehicle_01")
    part_tag: bpy.props.EnumProperty(
        name="Etiqueta",
        items=[(t, t, f"Etiquetar malla seleccionada como {t}") for t in INTERACTABLE_TAGS],
        default="DOOR_FL",
    )


class BEAMNGSLOT_OT_RunPipeline(bpy.types.Operator):
    bl_idname = "beamngslot.run_pipeline"
    bl_label = "Preparar Vehículo (Automático)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.beamngslot_props
        res = run_full_pipeline(
            max_tex_size=props.max_tex_size,
            secondary_tex_size=props.secondary_tex_size,
            rotate_z_deg=props.rotate_z_deg,
            auto_orient=True,
            auto_hinges=props.auto_hinges,
            strip_dmg_and_driver=props.strip_dmg_and_driver,
        )
        self.report(
            {"INFO"},
            f"Listo: {res['normalize']['meshes']} mallas, {len(res['tagged_parts'])} partes "
            f"({res['parented_subparts']} subpiezas), {len(res['resized_textures'])} texturas optimizadas.",
        )
        return {"FINISHED"}


class BEAMNGSLOT_OT_SetHingeToCursor(bpy.types.Operator):
    bl_idname = "beamngslot.set_hinge_to_cursor"
    bl_label = "Fijar Bisagra al Cursor 3D"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        obj = context.active_object
        if not obj or obj.type != "MESH":
            self.report({"WARNING"}, "Selecciona primero la malla de la puerta, capó o baúl.")
            return {"CANCELLED"}
        cursor_pos = context.scene.cursor.location.copy()
        set_origin_to_world_point(obj, cursor_pos)
        self.report({"INFO"}, f"Bisagra fijada en {tuple(round(v, 3) for v in cursor_pos)} para '{obj.name}'.")
        return {"FINISHED"}


class BEAMNGSLOT_OT_TagSelectedPart(bpy.types.Operator):
    bl_idname = "beamngslot.tag_selected_part"
    bl_label = "Etiquetar Malla Seleccionada"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        obj = context.active_object
        if not obj or obj.type != "MESH":
            self.report({"WARNING"}, "Selecciona primero una malla.")
            return {"CANCELLED"}
        tag = context.scene.beamngslot_props.part_tag
        clean_name = obj.name
        for known in INTERACTABLE_TAGS:
            if clean_name.startswith(f"{known}_"):
                clean_name = clean_name[len(known) + 1 :]
                break
        obj.name = f"{tag}_{clean_name}"
        self.report({"INFO"}, f"Renombrado a '{obj.name}'.")
        return {"FINISHED"}


class BEAMNGSLOT_OT_ExportGlb(bpy.types.Operator):
    bl_idname = "beamngslot.export_glb"
    bl_label = "Exportar a GarageData/cars"

    def execute(self, context):
        props = context.scene.beamngslot_props
        export_dir = bpy.path.abspath(props.export_dir)
        name = props.export_name.strip() or "vehicle"
        if not name.lower().endswith(".glb"):
            name += ".glb"
        saved = export_showroom_glb(os.path.join(export_dir, name), use_jpeg=True)
        self.report({"INFO"}, f"Exportado correctamente: {saved}")
        return {"FINISHED"}


class BEAMNGSLOT_PT_MainPanel(bpy.types.Panel):
    bl_label = "BeamNGSlot Car Prep"
    bl_idname = "BEAMNGSLOT_PT_main_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "BeamNGSlot"

    def draw(self, context):
        layout = self.layout
        props = context.scene.beamngslot_props

        box = layout.box()
        box.label(text="1. Normalización automática", icon="MODIFIER")
        box.prop(props, "max_tex_size")
        box.prop(props, "secondary_tex_size")
        box.prop(props, "strip_dmg_and_driver")
        box.prop(props, "auto_hinges")
        box.prop(props, "rotate_z_deg")
        box.operator("beamngslot.run_pipeline", icon="PLAY")

        box2 = layout.box()
        box2.label(text="2. Ajuste fino de bisagras", icon="PIVOT_CURSOR")
        box2.prop(props, "part_tag")
        box2.operator("beamngslot.tag_selected_part", icon="SORTALPHA")
        box2.operator("beamngslot.set_hinge_to_cursor", icon="EMPTY_AXIS")

        box3 = layout.box()
        box3.label(text="3. Exportar al Showroom", icon="EXPORT")
        box3.prop(props, "export_dir")
        box3.prop(props, "export_name")
        box3.operator("beamngslot.export_glb", icon="CHECKMARK")


CLASSES = (
    BEAMNGSLOT_PG_Settings,
    BEAMNGSLOT_OT_RunPipeline,
    BEAMNGSLOT_OT_SetHingeToCursor,
    BEAMNGSLOT_OT_TagSelectedPart,
    BEAMNGSLOT_OT_ExportGlb,
    BEAMNGSLOT_PT_MainPanel,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.beamngslot_props = bpy.props.PointerProperty(type=BEAMNGSLOT_PG_Settings)


def unregister():
    if hasattr(bpy.types.Scene, "beamngslot_props"):
        del bpy.types.Scene.beamngslot_props
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)


# ---------------------------------------------------------------------------
# Modo CLI Headless
# ---------------------------------------------------------------------------

def _parse_cli_args():
    if "--" not in sys.argv:
        return None
    argv = sys.argv[sys.argv.index("--") + 1 :]
    parser = argparse.ArgumentParser(description="BeamNGSlot CLI Car Prep Pipeline")
    parser.add_argument("--input", required=True, help="Ruta al archivo .glb/.gltf exportado de BeamNG")
    parser.add_argument("--output", required=True, help="Ruta de salida del archivo .glb procesado")
    parser.add_argument("--max-tex", type=int, default=2048, help="Resolución máxima de texturas principales en px")
    parser.add_argument("--sec-tex", type=int, default=1024, help="Resolución máxima de mapas PBR auxiliares en px")
    parser.add_argument("--rotate-z", type=float, default=0.0, help="Rotación horizontal manual en grados")
    parser.add_argument("--keep-dmg", action="store_true", help="Conservar mallas _dmg y props de conductor")
    parser.add_argument("--no-auto-hinges", action="store_true", help="No mover pivotes automáticamente")
    return parser.parse_args(argv)


def _run_cli(args):
    bpy.ops.wm.read_factory_settings(use_empty=True)

    in_path = Path(args.input).resolve()
    if not in_path.exists():
        raise FileNotFoundError(f"Archivo de entrada no encontrado: {in_path}")

    print(f"[BeamNGSlot] Importando: {in_path}")
    bpy.ops.import_scene.gltf(filepath=str(in_path))

    report = run_full_pipeline(
        max_tex_size=args.max_tex,
        secondary_tex_size=args.sec_tex,
        rotate_z_deg=args.rotate_z,
        auto_orient=True,
        auto_hinges=not args.no_auto_hinges,
        strip_dmg_and_driver=not args.keep_dmg,
        source_glb_path=str(in_path),
    )
    out_file = export_showroom_glb(args.output, use_jpeg=True)

    in_mb = in_path.stat().st_size / (1024 * 1024)
    out_mb = Path(out_file).stat().st_size / (1024 * 1024)

    print("[BeamNGSlot] === RESUMEN DE PROCESAMIENTO ===")
    print(f"  Tamaño              : {in_mb:.2f} MB -> {out_mb:.2f} MB")
    print(f"  Mallas finales      : {report['normalize']['meshes']} (limpiadas: {report['removed_helpers']})")
    print(f"  Auto-rotación Z (°) : {report['auto_rotate_z']} (horneada a identidad)")
    print(f"  Dimensiones (m)     : {report['normalize']['size']} | Base Z: {report['normalize']['min_z']}")
    print(f"  Texturas optimizadas: {len(report['resized_textures'])}")
    print(f"  Pinturas BeamNG     : {report['materials']['paint']}")
    print(f"  Interior oscuro     : {report['materials']['dark_interior']}")
    print(f"  Partes etiquetadas  : {report['tagged_parts']}")
    print(f"  Subpiezas agrupadas : {report['parented_subparts']}")
    print(f"  Bisagras auto       : {report['hinges']}")
    print(f"  Exportado en        : {out_file}")


if __name__ == "__main__":
    cli_args = _parse_cli_args()
    if cli_args is not None:
        _run_cli(cli_args)
    else:
        register()
