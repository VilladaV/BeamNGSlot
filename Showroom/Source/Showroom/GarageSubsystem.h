// Copyright (c) 2026 VilladaV (BeamNGSlot). MIT License.

#pragma once

#include "CoreMinimal.h"
#include "Subsystems/GameInstanceSubsystem.h"
#include "ShowroomTypes.h"
#include "GarageSubsystem.generated.h"

/**
 * Subsistema responsable de resolver el directorio externo GarageData,
 * descubrir archivos .glb en tiempo de ejecución y persistir garage.json.
 */
UCLASS()
class SHOWROOM_API UGarageSubsystem : public UGameInstanceSubsystem
{
	GENERATED_BODY()

public:
	virtual void Initialize(FSubsystemCollectionBase& Collection) override;

	/** Devuelve la ruta absoluta al directorio GarageData/. */
	UFUNCTION(BlueprintCallable, BlueprintPure, Category = "Showroom|Garage")
	FString GetGarageDataDir() const;

	/** Devuelve la ruta absoluta al directorio de vehículos (.glb). */
	UFUNCTION(BlueprintCallable, BlueprintPure, Category = "Showroom|Garage")
	FString GetCarsFolderPath() const;

	/** Devuelve la ruta absoluta al archivo garage.json. */
	UFUNCTION(BlueprintCallable, BlueprintPure, Category = "Showroom|Garage")
	FString GetGarageJsonPath() const;

	/** Carga garage.json desde disco. Si no existe, inicializa una configuración válida. */
	UFUNCTION(BlueprintCallable, Category = "Showroom|Garage")
	bool LoadGarageConfig();

	/** Guarda el estado actual de la configuración en garage.json. */
	UFUNCTION(BlueprintCallable, Category = "Showroom|Garage")
	bool SaveGarageConfig();

	/**
	 * Escanea GarageData/cars/*.glb y registra automáticamente cualquier vehículo nuevo
	 * no presente aún en garage.json, asignándole el primer slot libre si existe.
	 */
	UFUNCTION(BlueprintCallable, Category = "Showroom|Garage")
	int32 ScanCarsFolderAndSync();

	/** Asegura que exista un conjunto de slots base cuando el archivo garage.json aún no define ninguno. */
	UFUNCTION(BlueprintCallable, Category = "Showroom|Garage")
	void EnsureDefaultSlots(const TArray<FParkingSlotData>& FallbackSlots);

	/** Busca un slot por ID. */
	UFUNCTION(BlueprintCallable, BlueprintPure, Category = "Showroom|Garage")
	bool FindSlotById(const FString& SlotId, FParkingSlotData& OutSlot) const;

	/** Devuelve el primer SlotId no ocupado por ningún vehículo actualmente en modo Slot. */
	UFUNCTION(BlueprintCallable, BlueprintPure, Category = "Showroom|Garage")
	FString FindFirstFreeSlotId() const;

	/** Actualiza el registro de un vehículo existente por ID. */
	UFUNCTION(BlueprintCallable, Category = "Showroom|Garage")
	bool UpdateVehicleEntry(const FVehicleEntryData& UpdatedEntry);

	/** Obtiene una referencia de solo lectura a la configuración cargada. */
	UFUNCTION(BlueprintCallable, BlueprintPure, Category = "Showroom|Garage")
	const FGarageConfigData& GetConfig() const { return Config; }

	FGarageConfigData& GetMutableConfig() { return Config; }

private:
	FString ResolveGarageDataDirectory() const;
	static FString MakeSafeVehicleId(const FString& FileName);
	static FString MakeDisplayNameFromFile(const FString& FileName);

	UPROPERTY()
	FGarageConfigData Config;

	FString GarageDataDir;
};
