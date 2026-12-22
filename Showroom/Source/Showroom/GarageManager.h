// Copyright (c) 2026 VilladaV (BeamNGSlot). MIT License.

#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "ShowroomTypes.h"
#include "GarageManager.generated.h"

class AShowroomVehicleActor;
class UGarageSubsystem;

/**
 * Actor colocable en el nivel del showroom que coordina el escaneo de GarageData/cars/,
 * el instanciado de vehículos .glb, el movimiento entre slots y la persistencia en garage.json.
 */
UCLASS(Blueprintable)
class SHOWROOM_API AGarageManager : public AActor
{
	GENERATED_BODY()

public:
	AGarageManager();

	virtual void BeginPlay() override;

	/** Reescanea GarageData/cars/ y sincroniza los vehículos en la escena sin reiniciar el juego. */
	UFUNCTION(BlueprintCallable, Category = "Showroom|Garage")
	int32 ReloadGarage();

	/** Mueve un vehículo a un slot específico y guarda en garage.json. */
	UFUNCTION(BlueprintCallable, Category = "Showroom|Garage")
	bool MoveVehicleToSlot(const FString& VehicleId, const FString& SlotId);

	/** Mueve un vehículo al siguiente slot libre disponible y guarda en garage.json. */
	UFUNCTION(BlueprintCallable, Category = "Showroom|Garage")
	bool CycleVehicleToNextFreeSlot(AShowroomVehicleActor* Vehicle);

	/** Actualiza la posición manual libre de un vehículo y persiste en garage.json. */
	UFUNCTION(BlueprintCallable, Category = "Showroom|Garage")
	bool SaveVehicleFreeTransform(AShowroomVehicleActor* Vehicle);

	/** Sincroniza el estado de todos los vehículos activos y escribe garage.json. */
	UFUNCTION(BlueprintCallable, Category = "Showroom|Garage")
	bool SaveAllVehiclesToJson();

	UFUNCTION(BlueprintCallable, BlueprintPure, Category = "Showroom|Garage")
	int32 GetSpawnedVehicleCount() const { return SpawnedVehicles.Num(); }

	/** Clase de vehículo a instanciar (permite usar una subclase Blueprint personalizada). */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Config")
	TSubclassOf<AShowroomVehicleActor> VehicleActorClass;

	/** Master Materials opcionales para mejorar pintura, vidrios, cromo, caucho y luces en runtime. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Config")
	FShowroomMaterialOverrides MaterialOverrides;

	/** Slots de parqueo por defecto si garage.json aún no define slots propios. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Config")
	TArray<FParkingSlotData> DefaultSlots;

protected:
	void BuildInitialDefaultSlotsIfEmpty();
	AShowroomVehicleActor* SpawnVehicleForEntry(const FVehicleEntryData& Entry);
	FTransform ResolveTransformForEntry(const FVehicleEntryData& Entry, const UGarageSubsystem* Subsystem) const;
	UGarageSubsystem* GetGarageSubsystem() const;

	UPROPERTY(Transient)
	TMap<FString, TObjectPtr<AShowroomVehicleActor>> SpawnedVehicles;
};
