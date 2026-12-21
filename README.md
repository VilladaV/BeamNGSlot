# BeamNGSlot

**Showroom 3D interactivo en Unreal Engine 5.9 para la visualización, organización e inspección en tiempo real de colecciones de vehículos exportados desde BeamNG.drive.**

BeamNGSlot desacopla completamente los activos 3D del ejecutable mediante carga dinámica de archivos `.glb` en tiempo de ejecución (`glTFRuntime`) y persistencia de distribución en JSON, permitiendo exhibir flotas completas simultáneamente con fidelidad visual de concesionario e iluminación precalculada de alto rendimiento.

---

## Características principales

- **Carga dinámica de vehículos sin recompilación:** Lee automáticamente archivos `.glb` desde un directorio local externo (`GarageData/cars/`) en tiempo de ejecución. Agregar o actualizar un vehículo en la colección no requiere reabrir Unreal Editor ni volver a empaquetar el binario.
- **Persistencia de flota en JSON:** Almacena la ubicación, rotación, slot asignado y metadatos de cada vehículo en `GarageData/garage.json`, permitiendo reordenar libremente los autos entre slots o posicionarlos manualmente en la escena.
- **Inspección interactiva:** Exploración libre en primera persona alrededor de la colección, apertura y cierre animado de componentes articulados (puertas, capó, baúl) y transición de cámara hacia el interior del vehículo.
- **Pipeline de renderizado optimizado:** Iluminación arquitectónica precalculada (*Baked Lighting* + *Volumetric Lightmaps* + *Reflection Captures*) en lugar de trazado dinámico pesado, combinada con *Material Overrides* en runtime para shaders automotrices (pintura *Clear Coat*, vidrio, cromo, caucho y farolas emisivas).
- **Pipeline automatizado de preparación en Blender:** Scripts en Python (`bpy`) para estandarizar escala, orientación, optimización de texturas, nomenclatura de bisagras y puntos de cámara interior sobre los modelos exportados desde BeamNG.drive.

---

## Arquitectura del sistema

```text
BeamNG.drive (.glb)
        │
        ▼
Pipeline Blender (Python)
  ├─ Normalización de escala y origen (Z = 0)
  ├─ Optimización de texturas y materiales base
  └─ Convención de bisagras (DOOR_*, HOOD, TRUNK) y asiento (SEAT_DRIVER)
        │
        ▼
Carpeta externa Windows (GarageData/)
  ├─ cars/*.glb          ◄── Activos de la colección
  └─ garage.json         ◄── Slots, transformaciones y configuración
        │
        ▼
Ejecutable Unreal Engine 5.9 + glTFRuntime
  ├─ Detección y carga asíncrona de .glb en runtime
  ├─ Inyección de Master Materials automotrices (Material Overrides)
  ├─ Vinculación automática de partes interactuables por jerarquía
  └─ Modo recorrido + modo organización de slots
```

---

## Stack tecnológico

| Componente | Tecnología |
| :--- | :--- |
| Motor 3D | Unreal Engine 5.9 |
| Carga glTF en runtime | [glTFRuntime](https://github.com/rdeioris/glTFRuntime) (C++ / Blueprints) |
| Procesamiento de assets 3D | Blender 5.2+ (Python `bpy`) |
| Importación de escenarios | [BeamNGLevelImporter](https://github.com/PrzemekWolw/BeamNGLevelImporter) |
| Persistencia de datos | JSON (`GarageData/garage.json`) |
| Automatización de editor | Unreal Engine 5.9 MCP |

---

## Estructura del repositorio

```text
BeamNGSlot/
├── Showroom/                  # Proyecto Unreal Engine 5.9 (.uproject, Blueprints, shaders, C++)
│   └── Plugins/
│       └── glTFRuntime/       # Plugin externo (no versionado; ver sección de instalación)
├── GarageData/                # Datos externos leídos en tiempo de ejecución
│   ├── cars/                  # Directorio para archivos .glb procesados (ignorado en Git)
│   └── garage.json            # Esquema de persistencia de posiciones y slots
├── scripts/
│   └── blender/               # Scripts de automatización en Python para Blender
├── tools/                     # Herramientas externas auxiliares (ignoradas en Git)
├── .gitignore
└── README.md
```

---

## Requisitos e instalación

### Requisitos previos
- **Windows 10 / 11 (x64)**
- **Unreal Engine 5.9**
- **Visual Studio 2026** (Build Tools o Community) con *Desktop development with C++*, *MSVC v14.50* y *Windows 11 SDK*
- **Blender 5.0+** (recomendado 5.2 LTS)
- **BeamNG.drive** (para la exportación de vehículos y entornos de usuario)

### Configuración inicial del entorno

1. **Clonar el repositorio:**
   ```bash
   git clone https://github.com/VilladaV/BeamNGSlot.git
   cd BeamNGSlot
   ```

2. **Instalar el plugin `glTFRuntime` (con soporte para UE 5.9):**
   ```bash
   git clone --depth 1 https://github.com/rdeioris/glTFRuntime.git Showroom/Plugins/glTFRuntime
   ```

3. **Instalar el addon `BeamNGLevelImporter` en Blender (opcional, para extracción de entornos):**
   Clonar [PrzemekWolw/BeamNGLevelImporter](https://github.com/PrzemekWolw/BeamNGLevelImporter) e instalar la carpeta `BeamNGLevelImporter/` como add-on en Blender.

4. **Agregar vehículos a la colección:**
   Colocar los archivos `.glb` procesados dentro de `GarageData/cars/`. La aplicación detectará los vehículos disponibles y sincronizará su posición con `GarageData/garage.json`.

---

## Convención de nodos para interactividad

Para que el showroom detecte automáticamente las partes móviles y la vista interior de cualquier `.glb` cargado dinámicamente, la jerarquía del modelo utiliza los siguientes prefijos:

| Prefijo / Nodo | Comportamiento en el Showroom |
| :--- | :--- |
| `DOOR_FL`, `DOOR_FR`, `DOOR_RL`, `DOOR_RR` | Puertas articuladas sobre su pivote de bisagra |
| `HOOD` | Capó articulado |
| `TRUNK` | Baúl / compuerta trasera articulada |
| `SEAT_DRIVER` | Punto de anclaje de cámara para inspección interior |

---

## Aviso sobre activos de terceros

Este repositorio contiene exclusivamente código fuente, configuración de motor, shaders, esquemas y scripts propios. **No incluye modelos, mapas, texturas ni archivos propietarios de BeamNG.drive.** Cada usuario debe exportar sus propios activos desde su instalación legal del juego.

---

## Licencia

Proyecto desarrollado bajo licencia MIT para el código y scripts originales del repositorio.
