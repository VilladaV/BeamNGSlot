// Copyright (c) 2026 VilladaV (BeamNGSlot). MIT License.

#pragma once

#include "CoreMinimal.h"
#include "ShowroomTypes.generated.h"

UENUM(BlueprintType)
enum class EShowroomPlacementMode : uint8
{
	Slot UMETA(DisplayName = "Slot"),
	Free UMETA(DisplayName = "Free")
};

UENUM(BlueprintType)
enum class EShowroomPartType : uint8
{
	Unknown UMETA(DisplayName = "Unknown"),
	DoorFL  UMETA(DisplayName = "Door Front Left"),
	DoorFR  UMETA(DisplayName = "Door Front Right"),
	DoorRL  UMETA(DisplayName = "Door Rear Left"),
	DoorRR  UMETA(DisplayName = "Door Rear Right"),
	Hood    UMETA(DisplayName = "Hood"),
	Trunk   UMETA(DisplayName = "Trunk")
};

USTRUCT(BlueprintType)
struct FShowroomTransformData
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	FVector Location = FVector::ZeroVector;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	FRotator Rotation = FRotator::ZeroRotator;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	float Scale = 1.0f;

	FTransform ToTransform() const
	{
		return FTransform(Rotation, Location, FVector(FMath::Max(0.01f, Scale)));
	}

	static FShowroomTransformData FromTransform(const FTransform& InTransform)
	{
		FShowroomTransformData Out;
		Out.Location = InTransform.GetLocation();
		Out.Rotation = InTransform.Rotator();
		Out.Scale = static_cast<float>(InTransform.GetScale3D().X);
		return Out;
	}
};

USTRUCT(BlueprintType)
struct FParkingSlotData
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	FString SlotId;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	FString Label;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	FString Zone = TEXT("garage");

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	FShowroomTransformData Transform;
};

USTRUCT(BlueprintType)
struct FVehicleStateData
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	bool bLightsOn = false;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	TArray<FString> OpenParts;
};

USTRUCT(BlueprintType)
struct FVehicleEntryData
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	FString Id;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	FString DisplayName;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	FString File;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	bool bVisible = true;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	EShowroomPlacementMode PlacementMode = EShowroomPlacementMode::Slot;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	FString SlotId;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	FShowroomTransformData Transform;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	FVehicleStateData State;
};

USTRUCT(BlueprintType)
struct FGarageConfigData
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	int32 Version = 1;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	FString CarsFolder = TEXT("cars");

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	TArray<FParkingSlotData> Slots;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom")
	TArray<FVehicleEntryData> Vehicles;
};

USTRUCT(BlueprintType)
struct FShowroomMaterialOverrides
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Materials")
	TObjectPtr<UMaterialInterface> CarPaintMaterial = nullptr;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Materials")
	TObjectPtr<UMaterialInterface> GlassMaterial = nullptr;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Materials")
	TObjectPtr<UMaterialInterface> ChromeMaterial = nullptr;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Materials")
	TObjectPtr<UMaterialInterface> RubberMaterial = nullptr;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Materials")
	TObjectPtr<UMaterialInterface> EmissiveLightMaterial = nullptr;
};
