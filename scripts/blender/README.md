# Pipeline de Preparación de Vehículos (Blender)

`beamngslot_car_prep.py` estandariza archivos `.glb` exportados desde **BeamNG.drive** para su carga dinámica en **Unreal Engine 5.9** mediante `glTFRuntime`.

## Qué automatiza

1. **Normalización de escena:** Elimina cámaras y luces sobrantes, agrupa el vehículo bajo `VEHICLE_ROOT`, lo centra en `X/Y` y apoya el punto más bajo en `Z = 0`.
2. **Optimización de VRAM:** Reescala texturas empaquetadas que superen la resolución máxima definida (`2048 px` por defecto).
3. **Ajuste PBR base:** Configura valores consistentes en `Principled BSDF` (*Clear Coat*, vidrio, cromo, caucho) compatibles con los *Material Overrides* de Unreal.
4. **Detección de partes interactuables:** Identifica y etiqueta puertas, capó y baúl (`DOOR_FL`, `DOOR_FR`, `DOOR_RL`, `DOOR_RR`, `HOOD`, `TRUNK`) y crea el ancla de cámara interior `SEAT_DRIVER`.
5. **Ajuste rápido de bisagras (modo UI):** Permite mover el origen de rotación de cualquier puerta/capó al *3D Cursor* en un clic sin desplazar la geometría.

---

## Modo 1: Uso por línea de comandos (CLI Headless)

Ideal para procesar rápidamente un vehículo recién exportado de BeamNG sin abrir la interfaz de Blender:

```powershell
& "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe" `
  --background `
  --python scripts/blender/beamngslot_car_prep.py -- `
  --input "C:\ruta\al\auto_beamng.glb" `
  --output "GarageData\cars\auto_listo.glb" `
  --max-tex 2048
```

### Argumentos disponibles
- `--input`: Ruta al `.glb` o `.gltf` exportado desde BeamNG.drive.
- `--output`: Ruta destino del `.glb` listo para el showroom.
- `--max-tex`: Resolución máxima por textura en píxeles (por defecto `2048`).
- `--rotate-z`: Rotación horizontal opcional en grados (por defecto `0`).

---

## Modo 2: Add-on interactivo en Blender (para ajuste fino de bisagras)

1. Instalar y activar `scripts/blender/beamngslot_car_prep.py` desde **Edit → Preferences → Add-ons** (o ejecutarlo desde la pestaña *Scripting*).
2. Importar el `.glb` de BeamNG en Blender.
3. Abrir la barra lateral (`N`) → pestaña **BeamNGSlot**:
   - Pulsar **Preparar Vehículo (Automático)**.
   - Para cada puerta/capó que necesite pivote exacto: entrar en *Edit Mode*, seleccionar un vértice/arista de la bisagra, pulsar `Shift + S → Cursor to Selected`, volver a *Object Mode* y pulsar **Fijar Bisagra al Cursor 3D**.
   - Ajustar si hace falta la posición del nodo `SEAT_DRIVER` dentro del habitáculo.
   - Pulsar **Exportar a GarageData/cars**.
