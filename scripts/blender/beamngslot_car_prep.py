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
    "version": (0, 1, 0),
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

import bpy
from mathutils import Matrix, Vector


# ---------------------------------------------------------------------------
# Convenciones de nombres (sincronizadas con README.md y docs/ARCHITECTURE.md)
# ---------------------------------------------------------------------------

INTERACTABLE_TAGS = ("DOOR_FL", "DOOR_FR", "DOOR_RL", "DOOR_RR", "HOOD", "TRUNK")

# Patrones comunes en exportaciones glTF de BeamNG.drive (ordenados de más específico a más general)
PART_PATTERNS = [
    ("DOOR_FL", [r"door.*_fl\b", r"door.*front.*l\b", r"door_fl", r"frontdoor.*l\b", r"door_l\b", r"door_left"]),
    ("DOOR_FR", [r"door.*_fr\b", r"door.*front.*r\b", r"door_fr", r"frontdoor.*r\b", r"door_r\b", r"door_right"]),
    ("DOOR_RL", [r"door.*_rl\b", r"door.*rear.*l\b", r"door_rl", r"reardoor.*l\b"]),
    ("DOOR_RR", [r"door.*_rr\b", r"door.*rear.*r\b", r"door_rr", r"reardoor.*r\b"]),
    ("HOOD", [r"\bhood\b", r"_hood", r"hood_", r"\bbonnet\b", r"frunk"]),
    ("TRUNK", [r"\btrunk\b", r"_trunk", r"trunk_", r"tailgate", r"hatch", r"\bboot\b"]),
]

# Mallas secundarias que no deben robar el prefijo principal si existen mallas de puerta/capó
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
    "card",
    "speaker",
)

MATERIAL_PROFILES = {
    "paint": {
        "keywords": ("paint", "body", "carpaint", "exterior", "main"),
        "roughness": 0.12,
        "metallic": 0.25,
        "coat_weight": 1.0,
        "coat_roughness": 0.03,
    },
    "glass": {
        "keywords": ("glass", "window", "windshield", "windscreen"),
        "roughness": 0.04,
        "metallic": 0.0,
        "coat_weight": 0.5,
        "coat_roughness": 0.02,
    },
    "chrome": {
        "keywords": ("chrome", "mirror", "alloy", "rim", "wheel_metal"),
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


def remove_non_vehicle_helpers():
    """Elimina cámaras y luces sobrantes importadas con el glTF."""
    removed = 0
    for obj in list(bpy.context.scene.objects):
        if obj.type in {"CAMERA", "LIGHT"}:
            bpy.data.objects.remove(obj, do_unlink=True)
            removed += 1
    return removed


def compute_world_bounds(objects):
    """Calcula bounding box global (min_vec, max_vec) para una lista de objetos."""
    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    has_data = False

    for obj in objects:
        if obj.type != "MESH" or not obj.data or len(obj.data.vertices) == 0:
            continue
        has_data = True
        for corner in obj.bound_box:
            world_pt = obj.matrix_world @ Vector(corner)
            min_x = min(min_x, world_pt.x)
            min_y = min(min_y, world_pt.y)
            min_z = min(min_z, world_pt.z)
            max_x = max(max_x, world_pt.x)
            max_y = max(max_y, world_pt.y)
            max_z = max(max_z, world_pt.z)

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


def normalize_vehicle_transform(rotate_z_deg=0.0):
    """
    Centra el vehículo en X/Y, apoya su punto más bajo en Z = 0 y aplica rotación opcional en Z.
    """
    remove_non_vehicle_helpers()
    meshes = get_mesh_objects()
    if not meshes:
        return {"meshes": 0, "size": (0.0, 0.0, 0.0)}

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


def optimize_textures(max_size=2048):
    """Reescala imágenes empaquetadas o cargadas que superen max_size px para controlar la VRAM."""
    resized = []
    if max_size <= 0:
        return resized

    for img in bpy.data.images:
        if img.source != "FILE" or not img.has_data:
            continue
        w, h = img.size[0], img.size[1]
        if w <= 0 or h <= 0:
            continue
        largest = max(w, h)
        if largest > max_size:
            scale = max_size / float(largest)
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
    """
    Ajusta parámetros PBR base (Principled BSDF) para exportación glTF limpia y consistente
    con el sistema de Material Overrides en Unreal Engine 5.9.
    """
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
            if any(kw in lower_name for kw in cfg["keywords"]):
                matched_category = category
                _set_bsdf_input(bsdf, ("Roughness",), cfg["roughness"])
                _set_bsdf_input(bsdf, ("Metallic",), cfg["metallic"])
                # Blender 4.0+ usa "Coat Weight" / "Coat Roughness"; versiones anteriores "Clearcoat"
                _set_bsdf_input(bsdf, ("Coat Weight", "Clearcoat"), cfg["coat_weight"])
                _set_bsdf_input(bsdf, ("Coat Roughness", "Clearcoat Roughness"), cfg["coat_roughness"])
                break

        report[matched_category or "other"].append(mat.name)

    return report


def set_origin_to_world_point(obj, world_point):
    """Mueve el origen (pivote) de un objeto MESH al punto global indicado sin mover la geometría."""
    if obj.type != "MESH" or not obj.data:
        return False

    # Asegurar que la malla no sea compartida por otros objetos antes de modificar vértices
    if obj.data.users > 1:
        obj.data = obj.data.copy()

    inv_mat = obj.matrix_world.inverted()
    local_delta = inv_mat @ Vector(world_point)
    obj.data.transform(Matrix.Translation(-local_delta))

    # Compensar la posición global del objeto para que visualmente quede en el mismo sitio
    new_mat = obj.matrix_world.copy()
    new_mat.translation = Vector(world_point)
    obj.matrix_world = new_mat

    # Mantener hijos en su misma transformación global
    for child in obj.children:
        child.matrix_parent_inverse = obj.matrix_world.inverted()

    return True


def detect_and_tag_interactable_parts():
    """
    Detecta puertas, capó y baúl por patrones de nombre de BeamNG y los etiqueta con los
    prefijos estándar (DOOR_FL, DOOR_FR, DOOR_RL, DOOR_RR, HOOD, TRUNK).
    """
    meshes = get_mesh_objects()
    tagged = {}

    for tag, patterns in PART_PATTERNS:
        # Si ya existe un objeto con ese prefijo exacto, respetarlo
        existing = [m for m in meshes if m.name == tag or m.name.startswith(f"{tag}_")]
        if existing:
            tagged[tag] = existing[0].name
            continue

        candidates = []
        for obj in meshes:
            lname = obj.name.lower()
            if any(ex in lname for ex in EXCLUDE_FROM_MAIN_PART):
                continue
            if any(re.search(pat, lname) for pat in patterns):
                # Priorizar la malla más grande (panel exterior principal)
                dims = obj.dimensions
                volume_proxy = dims.x * dims.y + dims.y * dims.z + dims.x * dims.z
                candidates.append((volume_proxy, obj))

        if candidates:
            candidates.sort(key=lambda item: item[0], reverse=True)
            best_obj = candidates[0][1]
            if not best_obj.name.startswith(tag):
                best_obj.name = f"{tag}_{best_obj.name}"
            tagged[tag] = best_obj.name

    return tagged


def ensure_driver_seat_anchor():
    """
    Crea el Empty SEAT_DRIVER en una posición interior estimada si aún no existe.
    El usuario puede ajustarlo luego con precisión dentro del habitáculo en Blender.
    """
    existing = bpy.data.objects.get("SEAT_DRIVER")
    if existing is not None:
        return existing

    root = ensure_vehicle_root()
    meshes = get_mesh_objects()
    bmin, bmax = compute_world_bounds(meshes)
    size = bmax - bmin
    center = (bmin + bmax) * 0.5

    # Estimación conservadora dentro de la cabina (ligeramente desplazado al lado izquierdo)
    seat_pos = Vector((
        center.x - size.x * 0.18 if size.x < size.y else center.x,
        center.y if size.x < size.y else center.y + size.y * 0.18,
        bmin.z + size.z * 0.62,
    ))

    seat = bpy.data.objects.new("SEAT_DRIVER", None)
    seat.empty_display_type = "CONE"
    seat.empty_display_size = 0.25
    bpy.context.scene.collection.objects.link(seat)
    seat.parent = root
    seat.matrix_parent_inverse = root.matrix_world.inverted()
    seat.location = root.matrix_world.inverted() @ seat_pos
    return seat


def export_showroom_glb(filepath):
    """Exporta la escena optimizada a formato .glb compatible con glTFRuntime en UE 5.9."""
    out_path = Path(filepath)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    bpy.ops.export_scene.gltf(
        filepath=str(out_path),
        export_format="GLB",
        use_selection=False,
        export_yup=True,
        export_apply=True,
        export_texcoords=True,
        export_normals=True,
        export_materials="EXPORT",
        export_cameras=False,
        export_lights=False,
        export_animations=False,
    )
    return str(out_path)


def run_full_pipeline(max_tex_size=2048, rotate_z_deg=0.0):
    norm_info = normalize_vehicle_transform(rotate_z_deg=rotate_z_deg)
    resized_textures = optimize_textures(max_size=max_tex_size)
    mat_report = tune_pbr_materials()
    tagged_parts = detect_and_tag_interactable_parts()
    seat = ensure_driver_seat_anchor()
    return {
        "normalize": norm_info,
        "resized_textures": resized_textures,
        "materials": mat_report,
        "tagged_parts": tagged_parts,
        "seat": seat.name,
    }


# ---------------------------------------------------------------------------
# Interfaz de Add-on de Blender (Sidebar N -> BeamNGSlot)
# ---------------------------------------------------------------------------

class BEAMNGSLOT_PG_Settings(bpy.types.PropertyGroup):
    max_tex_size: bpy.props.IntProperty(
        name="Textura máx. (px)",
        description="Tamaño máximo permitido por textura al optimizar el vehículo",
        default=2048,
        min=256,
        max=4096,
    )
    rotate_z_deg: bpy.props.FloatProperty(
        name="Rotación Z (°)",
        description="Rotación horizontal opcional al normalizar el frente del vehículo",
        default=0.0,
        min=-180.0,
        max=180.0,
    )
    export_dir: bpy.props.StringProperty(
        name="Carpeta GarageData/cars",
        subtype="DIR_PATH",
        default=str(Path(__file__).resolve().parents[2] / "GarageData" / "cars")
        if "__file__" in globals()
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
    bl_description = "Centra en Z=0, optimiza texturas, ajusta PBR, detecta partes y crea SEAT_DRIVER"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.beamngslot_props
        res = run_full_pipeline(max_tex_size=props.max_tex_size, rotate_z_deg=props.rotate_z_deg)
        self.report(
            {"INFO"},
            f"Listo: {res['normalize']['meshes']} mallas, "
            f"{len(res['resized_textures'])} texturas optimizadas, "
            f"{len(res['tagged_parts'])} partes detectadas.",
        )
        return {"FINISHED"}


class BEAMNGSLOT_OT_SetHingeToCursor(bpy.types.Operator):
    bl_idname = "beamngslot.set_hinge_to_cursor"
    bl_label = "Fijar Bisagra al Cursor 3D"
    bl_description = "Mueve el pivote de rotación de la malla seleccionada al Cursor 3D sin desplazar la geometría"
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
        # Evitar duplicar prefijos previos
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
    bl_description = "Exporta el vehículo listo en formato .glb para Unreal Engine 5.9"

    def execute(self, context):
        props = context.scene.beamngslot_props
        export_dir = bpy.path.abspath(props.export_dir)
        name = props.export_name.strip() or "vehicle"
        if not name.lower().endswith(".glb"):
            name += ".glb"
        out_path = os.path.join(export_dir, name)
        saved = export_showroom_glb(out_path)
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
    parser.add_argument("--max-tex", type=int, default=2048, help="Resolución máxima de texturas en px")
    parser.add_argument("--rotate-z", type=float, default=0.0, help="Rotación horizontal opcional en grados")
    return parser.parse_args(argv)


def _run_cli(args):
    # Limpiar escena inicial
    bpy.ops.wm.read_factory_settings(use_empty=True)

    in_path = Path(args.input).resolve()
    if not in_path.exists():
        raise FileNotFoundError(f"Archivo de entrada no encontrado: {in_path}")

    print(f"[BeamNGSlot] Importando: {in_path}")
    bpy.ops.import_scene.gltf(filepath=str(in_path))

    report = run_full_pipeline(max_tex_size=args.max_tex, rotate_z_deg=args.rotate_z)
    out_file = export_showroom_glb(args.output)

    print("[BeamNGSlot] === RESUMEN DE PROCESAMIENTO ===")
    print(f"  Mallas procesadas   : {report['normalize']['meshes']}")
    print(f"  Dimensiones (m)     : {report['normalize']['size']}")
    print(f"  Base Z (m)          : {report['normalize']['min_z']}")
    print(f"  Texturas optimizadas: {len(report['resized_textures'])}")
    print(f"  Partes etiquetadas  : {report['tagged_parts']}")
    print(f"  Ancla interior      : {report['seat']}")
    print(f"  Exportado en        : {out_file}")


if __name__ == "__main__":
    cli_args = _parse_cli_args()
    if cli_args is not None:
        _run_cli(cli_args)
    else:
        register()
