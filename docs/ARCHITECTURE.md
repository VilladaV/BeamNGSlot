# Arquitectura Técnica — BeamNGSlot

Este documento describe el diseño técnico de **BeamNGSlot**, cubriendo el pipeline de preparación de activos, la arquitectura de carga dinámica en Unreal Engine 5.9, el sistema de iluminación optimizada y la persistencia externa en JSON.

---

## 1. Visión general del pipeline

```mermaid
flowchart LR
    A["BeamNG.drive (Exportador glTF)"] --> B["Archivo .glb crudo"]
    B --> C["Pipeline Blender (Python bpy)"]
    C --> D["GarageData/cars/*.glb"]
    E["GarageData/garage.json"] --> F["Unreal Engine 5.9 + glTFRuntime"]
    D --> F
    F --> G["Material Overrides PBR"]
    F --> H["Detector de Jerarquía (Bisagras / Asiento)"]
    F --> I["Showroom Interactivo (Recorrido + Editor de Slots)"]
    I -- "Guardar posiciones" --> E
```

### Principios de diseño
1. **Desacoplamiento total entre binario y colección:** El ejecutable empaquetado de Unreal Engine no contiene vehículos integrados. Toda la flota reside en `GarageData/cars/` y se descubre en tiempo de ejecución.
2. **Cero simulación física vehicular:** Los vehículos se instancian como mallas estáticas jerárquicas sin simulación JBeam ni física de suspensión activa, permitiendo exhibir flotas numerosas con tasa de cuadros estable.
3. **Convención sobre configuración:** La interactividad de cada vehículo (puertas, capó, baúl, cámara interior) se deduce automáticamente a partir de la nomenclatura de nodos del `.glb` y de sus nombres de material.

---

## 2. Arquitectura en Unreal Engine 5.9

```mermaid
classDiagram
    class UGarageSubsystem {
        +FString GarageDataPath
        +TArray~FParkingSlot~ Slots
        +TArray~FVehicleEntry~ Vehicles
        +ScanCarsFolder()
        +LoadGarageJson()
        +SaveGarageJson()
    }

    class AGarageManager {
        +TMap~FString, AShowroomVehicleActor*~ SpawnedVehicles
        +SpawnAllVehicles()
        +AssignVehicleToSlot(VehicleId, SlotId)
        +SetFreeTransform(VehicleId, Transform)
        +ReloadGarage()
    }

    class AShowroomVehicleActor {
        +UglTFRuntimeAsset* LoadedAsset
        +TMap~FName, USceneComponent*~ ArticulatedParts
        +USceneComponent* DriverSeatAnchor
        +LoadFromGlbAsync(FilePath)
        +ApplyMaterialOverrides()
        +TogglePart(PartName)
        +SetLightsEnabled(bEnabled)
    }

    class AShowroomCharacter {
        +bool bInsideVehicle
        +bool bPlacementMode
        +TraceInteractablePart()
        +EnterVehicleInterior(Vehicle)
        +ExitVehicleInterior()
        +SelectAndMoveVehicle()
    }

    UGarageSubsystem --> AGarageManager : provee estado y persistencia
    AGarageManager "1" *-- "0..*" AShowroomVehicleActor : instancia y administra
    AShowroomCharacter --> AShowroomVehicleActor : inspecciona / articula
    AShowroomCharacter --> AGarageManager : reubica / guarda cambios
```

### Módulos principales

#### A. `UGarageSubsystem` (Persistencia y descubrimiento)
- Resuelve la ruta a `GarageData/` (junto al ejecutable en builds empaquetados o relativa al proyecto en editor).
- Parsea `garage.json` siguiendo [garage.schema.json](../GarageData/garage.schema.json).
- Escanea `GarageData/cars/*.glb`: cualquier archivo nuevo no registrado todavía en `garage.json` se asigna automáticamente al primer slot libre (o a una zona de recepción por defecto) y queda listo para persistirse.

#### B. `AShowroomVehicleActor` (Carga asíncrona y jerarquía)
- Usa `glTFRuntime` en modo asíncrono para no congelar el hilo principal al abrir la escena con múltiples autos.
- **Material Overrides:** Al cargar las sub-mallas, inspecciona el nombre de cada material del `.glb` y aplica *Material Instances* derivadas de los *Master Materials* de Unreal preservando `BaseColor` y mapas normales del vehículo:
  - `*paint*`, `*body*`, `*carpaint*` → `M_Showroom_CarPaint` (Shading Model: Clear Coat)
  - `*glass*`, `*window*`, `*windshield*` → `M_Showroom_Glass` (Translucent / Thin Translucent con Fresnel)
  - `*chrome*`, `*metal*`, `*rim*` → `M_Showroom_Metal`
  - `*tire*`, `*rubber*` → `M_Showroom_Rubber`
  - `*light*`, `*headlight*`, `*taillight*` → `M_Showroom_EmissiveLight` (parámetro escalar `EmissiveIntensity` controlable en runtime)
- **Vinculación de partes interactuables:** Recorre los componentes creados por `glTFRuntime` y registra por prefijo:
  - `DOOR_FL`, `DOOR_FR`, `DOOR_RL`, `DOOR_RR`: rotación sobre eje local `Z` (Yaw), dirección de apertura izquierda/derecha según sufijo (`_L` vs `_R`).
  - `HOOD`: rotación sobre eje local `Y` (Pitch) desde el pivote de bisagra.
  - `TRUNK`: rotación sobre eje local `Y` (Pitch) en sentido opuesto al capó.
  - `SEAT_DRIVER`: componente ancla (`USceneComponent`) para posicionar la cámara del usuario dentro del habitáculo.

#### C. `AShowroomCharacter` (Modos de interacción)
1. **Modo Recorrido (por defecto):** Movimiento en primera persona, *Line Trace* desde el centro de cámara hacia el canal de interacción (`ECC_Interactable`). Al apuntar a una puerta/capó/baúl muestra indicación en HUD y permite abrir/cerrar suavemente (`Timeline` / interpolación). Permite entrar al interior (`SEAT_DRIVER`) con rotación libre de cámara dentro del habitáculo.
2. **Modo Organización:** Permite seleccionar un vehículo y:
   - Moverlo instantáneamente a cualquier `ParkingSlot` disponible desde el menú de slots.
   - Acomodarlo manualmente en posición libre (`placement_mode: "free"`) con traslación sobre el plano del suelo y rotación en Yaw.
   - Persistir los cambios en `GarageData/garage.json`.

---

## 3. Estrategia de iluminación y rendimiento

Para lograr acabado fotográfico de showroom con consumo reducido de GPU (sin depender de Lumen en tiempo real):

| Elemento | Configuración | Propósito |
| :--- | :--- | :--- |
| Escenario arquitectónico (casa y entorno) | Geometría estática con luz horneada (*GPU Lightmass*) | Rebote global de alta calidad a costo mínimo en runtime |
| Luces principales (Sol + focos de garaje) | Movilidad **Stationary** | Luz indirecta precalculada + sombras dinámicas nítidas para autos cargados en runtime |
| Iluminación indirecta sobre autos | **Volumetric Lightmaps** densos en zonas de parqueo | Integración natural de luz ambiental del garaje y exterior sobre mallas dinámicas |
| Reflejos de carrocería y vidrios | **Sphere / Box Reflection Captures** locales | Reflejos especulares realistas en pintura Clear Coat y cromados sin ray tracing |
| Presupuesto de texturas por vehículo | Límite configurable (2048 px carrocería, 1024 px secundarios) | Mantener el consumo de VRAM controlado con 20+ vehículos simultáneos |

---

## 4. Pipeline de preparación en Blender

El script `scripts/blender/beamngslot_car_prep.py` funciona tanto en modo **CLI headless** (automatización rápida) como en modo **Add-on con panel lateral en Blender** para el ajuste fino de bisagras:

1. Limpia objetos auxiliares innecesarios (cámaras/luces importadas).
2. Centra el vehículo en `X/Y` y apoya el punto más bajo de los neumáticos en `Z = 0`.
3. Reempaqueta y reescala texturas que excedan el máximo configurado (`max_tex_size`).
4. Detecta automáticamente mallas candidatas de puertas, capó y baúl según convenciones comunes de BeamNG y las renombra a `DOOR_FL`, `DOOR_FR`, `DOOR_RL`, `DOOR_RR`, `HOOD`, `TRUNK`.
5. Ofrece una herramienta de 1 clic (**Fijar Bisagra al Cursor 3D**) para posicionar el pivote de rotación exacto de cada puerta/capó sin mover su geometría, y un botón para ubicar `SEAT_DRIVER`.
6. Exporta el `.glb` final optimizado directamente a `GarageData/cars/`.
