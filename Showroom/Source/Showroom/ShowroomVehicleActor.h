// Copyright (c) 2026 VilladaV (BeamNGSlot). MIT License.

#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "ShowroomTypes.h"
#include "glTFRuntimeAsset.h"
#include "ShowroomVehicleActor.generated.h"

class UStaticMeshComponent;
class UMaterialInstanceDynamic;

USTRUCT()
struct FArticulatedPartState
{
	GENERATED_BODY()

	UPROPERTY()
	FName PartTag = NAME_None;

	UPROPERTY()
	EShowroomPartType PartType = EShowroomPartType::Unknown;

	UPROPERTY()
	TObjectPtr<USceneComponent> PivotComponent = nullptr;

	FRotator ClosedRelativeRotation = FRotator::ZeroRotator;
	FRotator OpenRotationOffset = FRotator::ZeroRotator;
	bool bIsOpen = false;
	float CurrentAlpha = 0.0f;
};

DECLARE_DYNAMIC_MULTICAST_DELEGATE_OneParam(FOnShowroomVehicleLoaded, AShowroomVehicleActor*, VehicleActor);

/**
 * Actor que carga dinámicamente un vehículo .glb con glTFRuntime preservando
 * jerarquía de nodos, bisagras interactuables (DOOR_*, HOOD, TRUNK), punto de
 * asiento (SEAT_DRIVER) y Material Overrides automotrices.
 */
UCLASS(Blueprintable)
class SHOWROOM_API AShowroomVehicleActor : public AActor
{
	GENERATED_BODY()

public:
	AShowroomVehicleActor();

	virtual void Tick(float DeltaTime) override;

	/** Inicia la carga asíncrona de un vehículo desde un archivo .glb externo. */
	UFUNCTION(BlueprintCallable, Category = "Showroom|Vehicle")
	void LoadVehicleFromEntry(const FVehicleEntryData& InEntry, const FString& AbsoluteGlbPath, const FShowroomMaterialOverrides& InOverrides);

	/** Alterna apertura/cierre de una parte articulada (ej. DOOR_FL, HOOD, TRUNK). */
	UFUNCTION(BlueprintCallable, Category = "Showroom|Vehicle")
	bool TogglePart(FName PartTag);

	/** Establece el estado abierto/cerrado de una parte articulada. */
	UFUNCTION(BlueprintCallable, Category = "Showroom|Vehicle")
	bool SetPartOpen(FName PartTag, bool bOpen);

	/** Resuelve si un componente golpeado por Line Trace pertenece a una parte articulada. */
	UFUNCTION(BlueprintCallable, BlueprintPure, Category = "Showroom|Vehicle")
	FName FindPartTagForComponent(const UPrimitiveComponent* HitComponent) const;

	/** Enciende o apaga las luces emisivas del vehículo. */
	UFUNCTION(BlueprintCallable, Category = "Showroom|Vehicle")
	void SetLightsEnabled(bool bEnabled);

	UFUNCTION(BlueprintCallable, BlueprintPure, Category = "Showroom|Vehicle")
	bool AreLightsEnabled() const { return bLightsOn; }

	/** Devuelve el transform en mundo del ancla interior SEAT_DRIVER (o un respaldo razonable). */
	UFUNCTION(BlueprintCallable, BlueprintPure, Category = "Showroom|Vehicle")
	FTransform GetDriverSeatWorldTransform() const;

	/** Obtiene los metadatos actuales sincronizados (incluyendo puertas abiertas y luces). */
	UFUNCTION(BlueprintCallable, BlueprintPure, Category = "Showroom|Vehicle")
	FVehicleEntryData GetCurrentEntryData() const;

	UPROPERTY(BlueprintAssignable, Category = "Showroom|Vehicle")
	FOnShowroomVehicleLoaded OnVehicleLoaded;

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category = "Showroom|Vehicle")
	FVehicleEntryData EntryData;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Animation")
	float HingeInterpSpeed = 6.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Animation")
	float DoorOpenAngleDeg = 65.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Animation")
	float HoodOpenAngleDeg = 48.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Animation")
	float TrunkOpenAngleDeg = 55.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Lighting")
	float HeadlightEmissiveIntensity = 12.0f;

protected:
	UFUNCTION()
	void HandleGlTFAssetLoaded(UglTFRuntimeAsset* LoadedAsset);

	void BuildSceneFromAsset(UglTFRuntimeAsset* LoadedAsset);
	void BuildNodeRecursive(UglTFRuntimeAsset* LoadedAsset, int32 NodeIndex, USceneComponent* ParentComp);
	void ApplyMaterialOverridesToMesh(UStaticMeshComponent* MeshComp);

	static EShowroomPartType DetectPartTypeFromName(const FString& NodeName, FName& OutTag);
	FRotator GetOpenRotationOffsetForType(EShowroomPartType PartType) const;

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category = "Showroom|Components")
	TObjectPtr<USceneComponent> VehicleRoot;

	UPROPERTY(Transient)
	TObjectPtr<UglTFRuntimeAsset> RuntimeAsset;

	UPROPERTY(Transient)
	FShowroomMaterialOverrides MaterialOverrides;

	UPROPERTY(Transient)
	TMap<FName, FArticulatedPartState> ArticulatedParts;

	UPROPERTY(Transient)
	TObjectPtr<USceneComponent> DriverSeatAnchor = nullptr;

	UPROPERTY(Transient)
	TArray<TObjectPtr<UMaterialInstanceDynamic>> EmissiveLightMaterials;

	bool bLightsOn = false;
	bool bIsLoaded = false;
	FString SourceGlbPath;
};
