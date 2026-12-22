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
    "version": (0, 2, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > BeamNGSlot",
    "description": "Normaliza vehículos .glb de BeamNG para carga dinámica en Unreal Engine 5.9 (glTFRuntime)",
    "category": "Import-Export",
}

import argparse
import math
import os
import re
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector


# ---------------------------------------------------------------------------
# Convenciones de nombres (sincronizadas con README.md y docs/ARCHITECTURE.md)
# ---------------------------------------------------------------------------

INTERACTABLE_TAGS = ("DOOR_FL", "DOOR_FR", "DOOR_RL", "DOOR_RR", "HOOD", "TRUNK")

# Patrones para detectar los paneles principales articulados en exportaciones de BeamNG
PART_PATTERNS = [
    ("DOOR_FL", [r"door.*_fl\b", r"door.*front.*l\b", r"door_fl", r"frontdoor.*l\b", r"door_l\b", r"door_left"]),
    ("DOOR_FR", [r"door.*_fr\b", r"door.*front.*r\b", r"door_fr", r"frontdoor.*r\b", r"door_r\b", r"door_right"]),
    ("DOOR_RL", [r"door.*_rl\b", r"door.*rear.*l\b", r"door_rl", r"reardoor.*l\b"]),
    ("DOOR_RR", [r"door.*_rr\b", r"door.*rear.*r\b", r"door_rr", r"reardoor.*r\b"]),
    ("HOOD", [r"\bhood\b", r"_hood\b", r"_hood\.", r"hood_", r"\bbonnet\b", r"frunk"]),
    ("TRUNK", [r"\btrunk\b", r"_trunk\b", r"trunk_", r"tailgate\b", r"_tailgate\b", r"hatch\b", r"\bboot\b"]),
]

# Patrones de subpiezas que deben moverse junto a su puerta/capó/baúl (vidrios, espejos, molduras)
SUBPART_PATTERNS = {
    "DOOR_FL": [r"doorglass.*_fl", r"door_fl_", r"doortrim.*_fl", r"doorpanel.*_fl", r"doorhandle.*_fl", r"mirror.*_l\b", r"mirror_l_", r"mirror_signal.*_l"],
    "DOOR_FR": [r"doorglass.*_fr", r"door_fr_", r"doortrim.*_fr", r"doorpanel.*_fr", r"doorhandle.*_fr", r"mirror.*_r\b", r"mirror_r_", r"mirror_signal.*_r"],
    "DOOR_RL": [r"doorglass.*_rl", r"door_rl_", r"doortrim.*_rl", r"doorpanel.*_rl", r"doorhandle.*_rl"],
    "DOOR_RR": [r"doorglass.*_rr", r"door_rr_", r"doortrim.*_rr", r"doorpanel.*_rr", r"doorhandle.*_rr"],
    "HOOD": [r"_hood_", r"hood_"],
    "TRUNK": [r"tailgateglass", r"tailgate_", r"trunkglass", r"trunk_", r"hatchglass", r"hatch_"],
}

# Mallas secundarias que no deben robar el prefijo principal si existen paneles de puerta/capó
EXCLUDE_FROM_MAIN_PART = (
    "glass",
    "window",
    "mirror",
    "handle",
    "panel",
    "interior",
    "trim",
    "hinge",
    "latch",
    "badge",
    "logo",
    "light",
    "chmsl",
    "card",
    "speaker",
)

# Patrones de objetos basura/auxiliares que BeamNG/mods incluyen en el .glb
GARBAGE_NODE_PATTERNS = (
    r"_dmg\b",
    r"_dmg\.",
    r"\bdmg_",
    r"\bhotw_",
    r"\binvis\b",
    r"glass_invisible",
    r"\bdummy\b",
    r"driver_prop",
    r"stig",
)

GARBAGE_MATERIAL_NAMES = ("invis", "glass_invisible", "hotw_anchor", "null")

# Sufijos de texturas auxiliares PBR que pueden reducirse de forma segura a 1024px para ahorrar VRAM
SECONDARY_TEX_HINTS = ("_r", "_m", "_cc", "_ao", "_b", "_p", "_n", ".normal", "rough", "metal", "spec", "occ")

MATERIAL_PROFILES = {
    "paint": {
        "keywords": ("paint", "carpaint"),
        "roughness": 0.12,
        "metallic": 0.25,
        "coat_weight": 1.0,
        "coat_roughness": 0.03,
    },
    "glass": {
        "keywords": ("glass", "window", "windshield", "windscreen"),
        "exclude": ("invis", "dmg"),
        "roughness": 0.04,
        "metallic": 0.0,
        "coat_weight": 0.5,
        "coat_roughness": 0.02,
    },
    "chrome": {
        "keywords": ("chrome", "alloy", "rim", "silver"),
        "roughness": 0.08,
        "metallic": 1.0,
        "coat_weight": 0.0,
        "coat_roughness": 0.05,
    },
    "tire": {
        "keywords": ("tire", "tyre", "rubber"),
        "roughness": 0.78,
        "metallic": 0.0,
        "coat_weight": 0.0,
        "coat_roughness": 0.2,
    },
}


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


def strip_loose_vertices():
    """
    BeamNG exporta en glTF un buffer compartido de vértices. Limpiar vértices sueltos
    (sin caras conectadas) garantiza bounding boxes exactos por pieza y reduce peso.
    """
    cleaned_meshes = 0
    removed_verts = 0
    visited_meshes = set()

    for obj in get_mesh_objects():
        mesh = obj.data
        if not mesh or mesh.name in visited_meshes:
            continue
        visited_meshes.add(mesh.name)

        bm = bmesh.new()
        bm.from_mesh(mesh)
        loose = [v for v in bm.verts if len(v.link_faces) == 0]
        if loose:
            bmesh.ops.delete(bm, geom=loose, context="VERTS")
            bm.to_mesh(mesh)
            mesh.update()
            cleaned_meshes += 1
            removed_verts += len(loose)
        bm.free()

    return cleaned_meshes, removed_verts


def compute_world_bounds(objects):
    """Calcula bounding box global (min_vec, max_vec) a partir de los vértices reales."""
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
    """Crea o recupera el Empty raíz VEHICLE_ROOT y emparenta todos los nodos de nivel superior."""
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


def auto_orient_vehicle_forward(root, tagged_objects):
    """
    Asegura que el frente del vehículo mire hacia +Y en Blender (= +X Forward en Unreal Engine
    con glTFRuntime). Usa las posiciones reales de HOOD y TRUNK o DOOR_FL y DOOR_FR.
    """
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

    # Ángulo para alinear forward_vec con +Y (0, 1)
    target_angle = math.atan2(forward_vec.y, forward_vec.x)
    desired_angle = math.pi * 0.5  # +Y
    delta_deg = math.degrees(desired_angle - target_angle)
    # Redondear al múltiplo de 90° más cercano para evitar rotaciones accidentales
    snapped_deg = round(delta_deg / 90.0) * 90.0
    if abs(snapped_deg) >= 45.0:
        root.rotation_euler.z += math.radians(snapped_deg)
        bpy.context.view_layer.update()
        return snapped_deg
    return 0.0


def normalize_vehicle_transform(rotate_z_deg=0.0):
    """Centra el vehículo en X/Y, apoya el punto más bajo en Z = 0 y aplica rotación Z opcional."""
    meshes = get_mesh_objects()
    if not meshes:
        return {"meshes": 0, "size": (0.0, 0.0, 0.0), "min_z": 0.0}

    root = ensure_vehicle_root()

    if abs(rotate_z_deg) > 1e-4:
        root.rotation_euler.z += math.radians(rotate_z_deg)
        bpy.context.view_layer.update()

    bmin, bmax = compute_world_bounds(meshes)
    center_x = (bmin.x + bmax.x) * 0.5
    center_y = (bmin.y + bmax.y) * 0.5
    offset = Vector((-center_x, -center_y, -bmin.z))

    root.location += offset
    bpy.context.view_layer.update()

    bmin_new, bmax_new = compute_world_bounds(meshes)
    size = bmax_new - bmin_new
    return {
        "meshes": len(meshes),
        "size": (round(size.x, 3), round(size.y, 3), round(size.z, 3)),
        "min_z": round(bmin_new.z, 4),
    }


def optimize_textures(max_size=2048, secondary_max_size=1024):
    """
    Reescala texturas sobredimensionadas para reducir VRAM y peso del .glb.
    Las texturas auxiliares PBR (_r, _m, _cc, _ao, _n) se limitan a secondary_max_size.
    """
    resized = []
    if max_size <= 0:
        return resized

    for img in bpy.data.images:
        if img.source != "FILE" or not img.has_data:
            continue
        w, h = img.size[0], img.size[1]
        if w <= 0 or h <= 0:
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
                if img.packed_file is not None:
                    img.pack()
                resized.append((img.name, (w, h), (new_w, new_h)))
            except Exception as exc:
                print(f"[BeamNGSlot] Aviso: no se pudo reescalar {img.name}: {exc}")
    return resized


def _set_bsdf_input(bsdf, names, value):
    for name in names:
        sock = bsdf.inputs.get(name)
        if sock is not None and not sock.is_linked:
            sock.default_value = value
            return True
    return False


def tune_pbr_materials():
    """Ajusta parámetros PBR base (Principled BSDF) para exportación glTF limpia."""
    report = {k: [] for k in MATERIAL_PROFILES}
    report["other"] = []

    for mat in bpy.data.materials:
        if not mat or not mat.use_nodes or not mat.node_tree:
            continue
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is None:
            continue

        lower_name = mat.name.lower()
        matched_category = None
        for category, cfg in MATERIAL_PROFILES.items():
            excluded = cfg.get("exclude", ())
            if any(ex in lower_name for ex in excluded):
                continue
            if any(kw in lower_name for kw in cfg["keywords"]):
                matched_category = category
                _set_bsdf_input(bsdf, ("Roughness",), cfg["roughness"])
                _set_bsdf_input(bsdf, ("Metallic",), cfg["metallic"])
                _set_bsdf_input(bsdf, ("Coat Weight", "Clearcoat"), cfg["coat_weight"])
                _set_bsdf_input(bsdf, ("Coat Roughness", "Clearcoat Roughness"), cfg["coat_roughness"])
                break

        report[matched_category or "other"].append(mat.name)

    return report


def reparent_keep_transform(child, new_parent):
    """Emparenta child bajo new_parent preservando exactamente su transformación global."""
    if child == new_parent or child.parent == new_parent:
        return
    # Evitar ciclos de parentesco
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


def detect_tag_and_group_parts():
    """
    1. Detecta paneles principales (DOOR_FL, DOOR_FR, DOOR_RL, DOOR_RR, HOOD, TRUNK).
    2. Emparenta automáticamente vidrios, espejos, molduras y luces de cada puerta/baúl
       al panel correspondiente para que se muevan en bloque al abrir en Unreal.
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

    # Emparentar subpiezas (doorglass, mirrors, trim, tailgate glass/CHMSL) a su parte principal
    parented_count = 0
    main_set = set(tagged_objects.values())
    for tag, parent_obj in tagged_objects.items():
        sub_pats = SUBPART_PATTERNS.get(tag, [])
        if not sub_pats:
            continue
        for obj in meshes:
            if obj in main_set:
                continue
            lname = obj.name.lower()
            if any(re.search(pat, lname) for pat in sub_pats):
                reparent_keep_transform(obj, parent_obj)
                parented_count += 1

    return tagged_objects, parented_count


def apply_auto_hinge_pivots(tagged_objects):
    """
    Calcula un pivote de bisagra realista en el borde físico de cada parte articulada
    (asumiendo el vehículo ya orientado hacia +Y Forward, +X Right, +Z Up).
    """
    pivots = {}
    for tag, obj in tagged_objects.items():
        if obj.type != "MESH" or not obj.data or len(obj.data.vertices) == 0:
            continue

        bmin, bmax = compute_world_bounds([obj])
        center = (bmin + bmax) * 0.5

        if tag in ("DOOR_FL", "DOOR_RL"):
            # Bisagra en borde delantero-exterior izquierdo (-X, +Y)
            hinge = Vector((bmin.x + 0.02, bmax.y - 0.04, center.z))
        elif tag in ("DOOR_FR", "DOOR_RR"):
            # Bisagra en borde delantero-exterior derecho (+X, +Y)
            hinge = Vector((bmax.x - 0.02, bmax.y - 0.04, center.z))
        elif tag == "HOOD":
            # Bisagra en borde trasero-superior (cerca del parabrisas, -Y, +Z)
            hinge = Vector((center.x, bmin.y + 0.04, bmax.z - 0.02))
        elif tag == "TRUNK":
            # Bisagra en borde superior-delantero (techo/portón, +Y, +Z)
            hinge = Vector((center.x, bmax.y - 0.04, bmax.z - 0.02))
        else:
            continue

        set_origin_to_world_point(obj, hinge)
        pivots[tag] = tuple(round(v, 3) for v in hinge)

    return pivots


def ensure_driver_seat_anchor():
    """
    Crea el Empty SEAT_DRIVER orientado hacia +Y (frente del carro).
    Si existe una malla de asiento del conductor (*seat_FL* / *seat_L*), lo coloca
    justo a la altura de los ojos sobre ese asiento.
    """
    existing = bpy.data.objects.get("SEAT_DRIVER")
    if existing is not None:
        return existing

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
        # Altura aproximada de ojos sobre el asiento del conductor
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
    seat.matrix_parent_inverse = root.matrix_world.inverted()
    seat.matrix_world = Matrix.Translation(seat_pos)
    return seat


def export_showroom_glb(filepath, use_jpeg=True):
    """Exporta la escena optimizada a formato .glb compatible con glTFRuntime en UE 5.9."""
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
        export_kwargs["export_image_format"] = "JPEG"
        export_kwargs["export_image_quality"] = 85

    try:
        bpy.ops.export_scene.gltf(**export_kwargs)
    except TypeError:
        export_kwargs.pop("export_image_quality", None)
        export_kwargs.pop("export_image_format", None)
        bpy.ops.export_scene.gltf(**export_kwargs)

    return str(out_path)


def run_full_pipeline(max_tex_size=2048, secondary_tex_size=1024, rotate_z_deg=0.0, auto_orient=True, auto_hinges=True, strip_dmg_and_driver=True):
    removed = remove_non_vehicle_helpers(strip_dmg_and_driver=strip_dmg_and_driver)
    cleaned_meshes, removed_verts = strip_loose_vertices()
    root = ensure_vehicle_root()

    tagged_objects, parented_subparts = detect_tag_and_group_parts()

    auto_rot = 0.0
    if auto_orient and abs(rotate_z_deg) < 1e-4:
        auto_rot = auto_orient_vehicle_forward(root, tagged_objects)

    norm_info = normalize_vehicle_transform(rotate_z_deg=rotate_z_deg)
    hinges = apply_auto_hinge_pivots(tagged_objects) if auto_hinges else {}
    resized_textures = optimize_textures(max_size=max_tex_size, secondary_max_size=secondary_tex_size)
    mat_report = tune_pbr_materials()
    seat = ensure_driver_seat_anchor()

    return {
        "removed_helpers": len(removed),
        "cleaned_meshes": cleaned_meshes,
        "removed_verts": removed_verts,
        "auto_rotate_z": auto_rot,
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
    max_tex_size: bpy.props.IntProperty(
        name="Textura máx. (px)",
        description="Tamaño máximo para texturas principales (albedo)",
        default=2048,
        min=256,
        max=4096,
    )
    secondary_tex_size: bpy.props.IntProperty(
        name="Mapas PBR máx. (px)",
        description="Tamaño máximo para mapas auxiliares (roughness, metallic, AO, normal)",
        default=1024,
        min=256,
        max=2048,
    )
    rotate_z_deg: bpy.props.FloatProperty(
        name="Rotación Z manual (°)",
        description="Rotación horizontal manual adicional (0 = autodetección hacia +Y)",
        default=0.0,
        min=-180.0,
        max=180.0,
    )
    strip_dmg_and_driver: bpy.props.BoolProperty(
        name="Limpiar _dmg / conductor / invis",
        description="Elimina vidrios dañados (_dmg), mallas invisibles y props de conductor (hotw_*)",
        default=True,
    )
    auto_hinges: bpy.props.BoolProperty(
        name="Calcular bisagras automáticamente",
        description="Ubica el pivote estimado de puertas, capó y baúl automáticamente",
        default=True,
    )
    export_dir: bpy.props.StringProperty(
        name="Carpeta GarageData/cars",
        subtype="DIR_PATH",
        default=str(Path(__file__).resolve().parents[2] / "GarageData" / "cars")
        if "__file__" in globals() and len(Path(__file__).resolve().parents) > 2
        else "",
    )
    export_name: bpy.props.StringProperty(
        name="Nombre archivo (.glb)",
        default="vehicle_01",
    )
    part_tag: bpy.props.EnumProperty(
        name="Etiqueta",
        items=[(t, t, f"Etiquetar malla seleccionada como {t}") for t in INTERACTABLE_TAGS],
        default="DOOR_FL",
    )


class BEAMNGSLOT_OT_RunPipeline(bpy.types.Operator):
    bl_idname = "beamngslot.run_pipeline"
    bl_label = "Preparar Vehículo (Automático)"
    bl_description = "Limpia mallas basura, centra en Z=0, emparenta vidrios/espejos a puertas, calcula bisagras y optimiza texturas"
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
            f"Listo: {res['normalize']['meshes']} mallas, {res['removed_helpers']} limpiadas, "
            f"{len(res['tagged_parts'])} partes ({res['parented_subparts']} subpiezas agrupadas), "
            f"{len(res['resized_textures'])} texturas optimizadas.",
        )
        return {"FINISHED"}


class BEAMNGSLOT_OT_SetHingeToCursor(bpy.types.Operator):
    bl_idname = "beamngslot.set_hinge_to_cursor"
    bl_label = "Fijar Bisagra al Cursor 3D"
    bl_description = "Mueve el pivote de rotación de la malla seleccionada al Cursor 3D sin desplazar geometría ni hijos"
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
    bl_description = "Renombra el objeto activo con el prefijo estándar de BeamNGSlot"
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
    bl_description = "Exporta el vehículo optimizado en formato .glb para Unreal Engine 5.9"

    def execute(self, context):
        props = context.scene.beamngslot_props
        export_dir = bpy.path.abspath(props.export_dir)
        name = props.export_name.strip() or "vehicle"
        if not name.lower().endswith(".glb"):
            name += ".glb"
        out_path = os.path.join(export_dir, name)
        saved = export_showroom_glb(out_path, use_jpeg=True)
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
    )
    out_file = export_showroom_glb(args.output, use_jpeg=True)

    in_mb = in_path.stat().st_size / (1024 * 1024)
    out_mb = Path(out_file).stat().st_size / (1024 * 1024)

    print("[BeamNGSlot] === RESUMEN DE PROCESAMIENTO ===")
    print(f"  Tamaño              : {in_mb:.2f} MB -> {out_mb:.2f} MB")
    print(f"  Mallas finales      : {report['normalize']['meshes']} (limpiadas: {report['removed_helpers']})")
    print(f"  Vértices sueltos    : {report['removed_verts']} eliminados en {report['cleaned_meshes']} mallas")
    print(f"  Auto-rotación Z (°) : {report['auto_rotate_z']}")
    print(f"  Dimensiones (m)     : {report['normalize']['size']}")
    print(f"  Base Z (m)          : {report['normalize']['min_z']}")
    print(f"  Texturas optimizadas: {len(report['resized_textures'])}")
    print(f"  Partes etiquetadas  : {report['tagged_parts']}")
    print(f"  Subpiezas agrupadas : {report['parented_subparts']}")
    print(f"  Bisagras auto       : {report['hinges']}")
    print(f"  Ancla interior      : {report['seat']}")
    print(f"  Exportado en        : {out_file}")


if __name__ == "__main__":
    cli_args = _parse_cli_args()
    if cli_args is not None:
        _run_cli(cli_args)
    else:
        register()
