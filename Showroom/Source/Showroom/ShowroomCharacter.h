// Copyright (c) 2026 VilladaV (BeamNGSlot). MIT License.

#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Character.h"
#include "ShowroomCharacter.generated.h"

class UCameraComponent;
class AShowroomVehicleActor;
class AGarageManager;

/**
 * Personaje en primera persona del showroom:
 * - WASD + Mouse + Shift: recorrer el showroom
 * - E: abrir/cerrar puerta, capó o baúl al que apunta la mira
 * - F: entrar/salir del interior del vehículo (SEAT_DRIVER)
 * - L: encender/apagar luces del vehículo
 * - M: modo de colocación manual libre (Q/Z para rotar, M o clic izquierdo para soltar y guardar JSON)
 * - Tab: mover el vehículo al siguiente slot libre y guardar JSON
 * - R: recargar carpeta GarageData/cars/ en caliente
 */
UCLASS()
class SHOWROOM_API AShowroomCharacter : public ACharacter
{
	GENERATED_BODY()

public:
	AShowroomCharacter();

	virtual void BeginPlay() override;
	virtual void Tick(float DeltaTime) override;
	virtual void SetupPlayerInputComponent(UInputComponent* PlayerInputComponent) override;

	UFUNCTION(BlueprintCallable, BlueprintPure, Category = "Showroom|HUD")
	FString GetHudStatusText() const { return HudStatusText; }

	UFUNCTION(BlueprintCallable, BlueprintPure, Category = "Showroom|HUD")
	FString GetHudPromptText() const { return HudPromptText; }

	UFUNCTION(BlueprintCallable, BlueprintPure, Category = "Showroom|State")
	bool IsInsideVehicle() const { return bInsideVehicle; }

	UFUNCTION(BlueprintCallable, BlueprintPure, Category = "Showroom|State")
	bool IsPlacementModeActive() const;

protected:
	void OnMouseX(float Value);
	void OnMouseY(float Value);
	void OnZoomIn();
	void OnZoomOut();
	void OnInteractPart();
	void OnToggleInterior();
	void OnToggleLights();
	void OnTogglePlacementMode();
	void OnConfirmPlacement();
	void OnCycleSlot();
	void OnReloadGarage();

	void UpdateFocusTrace();
	void UpdateMovementFromKeys(float DeltaTime);
	void UpdatePlacementPreview(float DeltaTime);
	AGarageManager* FindGarageManager();

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category = "Showroom|Camera")
	TObjectPtr<UCameraComponent> FirstPersonCamera;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Interaction")
	float InteractionDistance = 450.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Interaction")
	float PlacementDistance = 550.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Interaction")
	float PlacementRotateSpeedDeg = 75.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Camera")
	float DefaultCameraFOV = 62.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Camera")
	float MinCameraFOV = 32.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Camera")
	float MaxCameraFOV = 82.0f;

	float TargetCameraFOV = 62.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Movement")
	float WalkSpeed = 280.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Showroom|Movement")
	float SprintSpeed = 560.0f;

	UPROPERTY(Transient)
	TObjectPtr<AShowroomVehicleActor> FocusedVehicle = nullptr;

	UPROPERTY(Transient)
	FName FocusedPartTag = NAME_None;

	UPROPERTY(Transient)
	TObjectPtr<AShowroomVehicleActor> SeatedVehicle = nullptr;

	UPROPERTY(Transient)
	TObjectPtr<AShowroomVehicleActor> MovingVehicle = nullptr;

	UPROPERTY(Transient)
	TObjectPtr<AGarageManager> CachedGarageManager = nullptr;

	bool bInsideVehicle = false;
	bool bPlacementMode = false;
	FTransform SavedStandingTransform;
	float PlacementYaw = 0.0f;

	FString HudStatusText;
	FString HudPromptText;
};
