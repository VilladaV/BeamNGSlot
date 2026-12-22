// Copyright (c) 2026 VilladaV (BeamNGSlot). MIT License.

#include "ShowroomCharacter.h"
#include "GarageManager.h"
#include "Showroom.h"
#include "ShowroomVehicleActor.h"
#include "Camera/CameraComponent.h"
#include "Components/CapsuleComponent.h"
#include "Components/InputComponent.h"
#include "Engine/World.h"
#include "GameFramework/CharacterMovementComponent.h"
#include "GameFramework/PlayerController.h"
#include "InputCoreTypes.h"
#include "Kismet/GameplayStatics.h"

AShowroomCharacter::AShowroomCharacter()
{
	PrimaryActorTick.bCanEverTick = true;

	GetCapsuleComponent()->InitCapsuleSize(34.0f, 88.0f);

	FirstPersonCamera = CreateDefaultSubobject<UCameraComponent>(TEXT("FirstPersonCamera"));
	FirstPersonCamera->SetupAttachment(GetCapsuleComponent());
	FirstPersonCamera->SetRelativeLocation(FVector(0.0f, 0.0f, 70.0f));
	FirstPersonCamera->bUsePawnControlRotation = true;
	FirstPersonCamera->SetFieldOfView(DefaultCameraFOV);
	TargetCameraFOV = DefaultCameraFOV;

	bUseControllerRotationPitch = false;
	bUseControllerRotationYaw = true;
	bUseControllerRotationRoll = false;

	if (UCharacterMovementComponent* MoveComp = GetCharacterMovement())
	{
		MoveComp->MaxWalkSpeed = WalkSpeed;
		MoveComp->BrakingDecelerationWalking = 2400.0f;
	}
}

void AShowroomCharacter::BeginPlay()
{
	Super::BeginPlay();
	CachedGarageManager = FindGarageManager();

	if (APlayerController* PC = Cast<APlayerController>(GetController()))
	{
		PC->SetShowMouseCursor(false);
		PC->SetInputMode(FInputModeGameOnly());
	}
}

bool AShowroomCharacter::IsPlacementModeActive() const
{
	return bPlacementMode && IsValid(MovingVehicle);
}

void AShowroomCharacter::SetupPlayerInputComponent(UInputComponent* PlayerInputComponent)
{
	Super::SetupPlayerInputComponent(PlayerInputComponent);
	if (!PlayerInputComponent)
	{
		return;
	}

	PlayerInputComponent->BindAxisKey(EKeys::MouseX, this, &AShowroomCharacter::OnMouseX);
	PlayerInputComponent->BindAxisKey(EKeys::MouseY, this, &AShowroomCharacter::OnMouseY);
	PlayerInputComponent->BindKey(EKeys::MouseScrollUp, IE_Pressed, this, &AShowroomCharacter::OnZoomIn);
	PlayerInputComponent->BindKey(EKeys::MouseScrollDown, IE_Pressed, this, &AShowroomCharacter::OnZoomOut);

	PlayerInputComponent->BindKey(EKeys::E, IE_Pressed, this, &AShowroomCharacter::OnInteractPart);
	PlayerInputComponent->BindKey(EKeys::F, IE_Pressed, this, &AShowroomCharacter::OnToggleInterior);
	PlayerInputComponent->BindKey(EKeys::L, IE_Pressed, this, &AShowroomCharacter::OnToggleLights);
	PlayerInputComponent->BindKey(EKeys::M, IE_Pressed, this, &AShowroomCharacter::OnTogglePlacementMode);
	PlayerInputComponent->BindKey(EKeys::LeftMouseButton, IE_Pressed, this, &AShowroomCharacter::OnConfirmPlacement);
	PlayerInputComponent->BindKey(EKeys::Tab, IE_Pressed, this, &AShowroomCharacter::OnCycleSlot);
	PlayerInputComponent->BindKey(EKeys::R, IE_Pressed, this, &AShowroomCharacter::OnReloadGarage);
}

void AShowroomCharacter::Tick(float DeltaTime)
{
	Super::Tick(DeltaTime);

	if (FirstPersonCamera && !FMath::IsNearlyEqual(FirstPersonCamera->FieldOfView, TargetCameraFOV, 0.05f))
	{
		const float NewFOV = FMath::FInterpTo(FirstPersonCamera->FieldOfView, TargetCameraFOV, DeltaTime, 10.0f);
		FirstPersonCamera->SetFieldOfView(NewFOV);
	}

	if (!bInsideVehicle)
	{
		UpdateMovementFromKeys(DeltaTime);
	}

	if (bPlacementMode && IsValid(MovingVehicle))
	{
		UpdatePlacementPreview(DeltaTime);
	}
	else
	{
		UpdateFocusTrace();
	}
}

void AShowroomCharacter::OnMouseX(float Value)
{
	if (FMath::Abs(Value) > KINDA_SMALL_NUMBER)
	{
		AddControllerYawInput(Value);
	}
}

void AShowroomCharacter::OnMouseY(float Value)
{
	if (FMath::Abs(Value) > KINDA_SMALL_NUMBER)
	{
		AddControllerPitchInput(-Value);
	}
}

void AShowroomCharacter::OnZoomIn()
{
	TargetCameraFOV = FMath::Clamp(TargetCameraFOV - 6.0f, MinCameraFOV, MaxCameraFOV);
}

void AShowroomCharacter::OnZoomOut()
{
	TargetCameraFOV = FMath::Clamp(TargetCameraFOV + 6.0f, MinCameraFOV, MaxCameraFOV);
}

void AShowroomCharacter::UpdateMovementFromKeys(float DeltaTime)
{
	APlayerController* PC = Cast<APlayerController>(GetController());
	if (!PC)
	{
		return;
	}

	const bool bSprint = PC->IsInputKeyDown(EKeys::LeftShift) || PC->IsInputKeyDown(EKeys::RightShift);
	if (UCharacterMovementComponent* MoveComp = GetCharacterMovement())
	{
		MoveComp->MaxWalkSpeed = bSprint ? SprintSpeed : WalkSpeed;
	}

	float Forward = 0.0f;
	float Right = 0.0f;
	if (PC->IsInputKeyDown(EKeys::W)) { Forward += 1.0f; }
	if (PC->IsInputKeyDown(EKeys::S)) { Forward -= 1.0f; }
	if (PC->IsInputKeyDown(EKeys::D)) { Right += 1.0f; }
	if (PC->IsInputKeyDown(EKeys::A)) { Right -= 1.0f; }

	const FRotator YawRot(0.0, GetControlRotation().Yaw, 0.0);
	const FVector ForwardDir = FRotationMatrix(YawRot).GetUnitAxis(EAxis::X);
	const FVector RightDir = FRotationMatrix(YawRot).GetUnitAxis(EAxis::Y);

	if (FMath::Abs(Forward) > KINDA_SMALL_NUMBER)
	{
		AddMovementInput(ForwardDir, Forward);
	}
	if (FMath::Abs(Right) > KINDA_SMALL_NUMBER)
	{
		AddMovementInput(RightDir, Right);
	}
}

void AShowroomCharacter::UpdateFocusTrace()
{
	FocusedVehicle = nullptr;
	FocusedPartTag = NAME_None;

	if (bInsideVehicle && IsValid(SeatedVehicle))
	{
		HudStatusText = FString::Printf(TEXT("Interior: %s"), *SeatedVehicle->EntryData.DisplayName);
		HudPromptText = TEXT("[F] Salir del vehiculo  |  [L] Luces  |  [R] Recargar carpeta");
		return;
	}

	UWorld* World = GetWorld();
	if (!World || !FirstPersonCamera)
	{
		return;
	}

	const FVector Start = FirstPersonCamera->GetComponentLocation();
	const FVector End = Start + (FirstPersonCamera->GetForwardVector() * InteractionDistance);

	FHitResult Hit;
	FCollisionQueryParams Params(SCENE_QUERY_STAT(ShowroomFocusTrace), true, this);
	if (World->LineTraceSingleByChannel(Hit, Start, End, ECC_Visibility, Params))
	{
		if (AShowroomVehicleActor* Vehicle = Cast<AShowroomVehicleActor>(Hit.GetActor()))
		{
			FocusedVehicle = Vehicle;
			FocusedPartTag = Vehicle->FindPartTagForComponent(Hit.GetComponent());

			HudStatusText = FString::Printf(TEXT("Vehiculo: %s (%s)"),
				*Vehicle->EntryData.DisplayName,
				Vehicle->EntryData.PlacementMode == EShowroomPlacementMode::Slot ? *Vehicle->EntryData.SlotId : TEXT("Libre"));

			if (FocusedPartTag != NAME_None)
			{
				HudPromptText = FString::Printf(TEXT("[E] Abrir/Cerrar %s  |  [F] Entrar  |  [L] Luces  |  [M] Mover  |  [Tab] Siguiente slot"), *FocusedPartTag.ToString());
			}
			else
			{
				HudPromptText = TEXT("[F] Entrar al interior  |  [L] Luces  |  [M] Mover manual  |  [Tab] Siguiente slot");
			}
			return;
		}
	}

	const int32 Count = CachedGarageManager ? CachedGarageManager->GetSpawnedVehicleCount() : 0;
	HudStatusText = FString::Printf(TEXT("BeamNGSlot Showroom — %d vehiculo(s) activos"), Count);
	HudPromptText = TEXT("WASD Mover  |  Shift Correr  |  Apunta a un auto para interactuar  |  [R] Recargar GarageData/cars");
}

void AShowroomCharacter::UpdatePlacementPreview(float DeltaTime)
{
	APlayerController* PC = Cast<APlayerController>(GetController());
	UWorld* World = GetWorld();
	if (!PC || !World || !IsValid(MovingVehicle) || !FirstPersonCamera)
	{
		return;
	}

	if (PC->IsInputKeyDown(EKeys::Q))
	{
		PlacementYaw -= PlacementRotateSpeedDeg * DeltaTime;
	}
	if (PC->IsInputKeyDown(EKeys::Z))
	{
		PlacementYaw += PlacementRotateSpeedDeg * DeltaTime;
	}

	const FVector CamLoc = FirstPersonCamera->GetComponentLocation();
	const FVector CamDir = FirstPersonCamera->GetForwardVector();
	const FVector TraceEnd = CamLoc + (CamDir * 2500.0f);

	FVector TargetPos = CamLoc + (FVector(CamDir.X, CamDir.Y, 0.0).GetSafeNormal() * PlacementDistance);
	TargetPos.Z = 0.0;

	FHitResult FloorHit;
	FCollisionQueryParams Params(SCENE_QUERY_STAT(ShowroomPlacementTrace), false, this);
	Params.AddIgnoredActor(MovingVehicle);
	if (World->LineTraceSingleByChannel(FloorHit, CamLoc, TraceEnd, ECC_Visibility, Params))
	{
		TargetPos = FloorHit.ImpactPoint;
	}

	const FVector CurrentLoc = MovingVehicle->GetActorLocation();
	const FVector SmoothedLoc = FMath::VInterpTo(CurrentLoc, TargetPos, DeltaTime, 14.0f);
	const FRotator NewRot(0.0, PlacementYaw, 0.0);
	MovingVehicle->SetActorLocationAndRotation(SmoothedLoc, NewRot, false, nullptr, ETeleportType::TeleportPhysics);

	HudStatusText = FString::Printf(TEXT("Moviendo: %s"), *MovingVehicle->EntryData.DisplayName);
	HudPromptText = TEXT("[Q / Z] Rotar  |  [Clic Izq / M] Soltar y guardar en garage.json");
}

void AShowroomCharacter::OnInteractPart()
{
	if (bPlacementMode || !IsValid(FocusedVehicle) || FocusedPartTag == NAME_None)
	{
		return;
	}

	if (FocusedVehicle->TogglePart(FocusedPartTag))
	{
		if (AGarageManager* Manager = FindGarageManager())
		{
			Manager->SaveAllVehiclesToJson();
		}
	}
}

void AShowroomCharacter::OnToggleInterior()
{
	if (bPlacementMode)
	{
		return;
	}

	if (bInsideVehicle)
	{
		// Salir del interior
		bInsideVehicle = false;
		SeatedVehicle = nullptr;
		SetActorEnableCollision(true);
		if (UCharacterMovementComponent* MoveComp = GetCharacterMovement())
		{
			MoveComp->SetMovementMode(MOVE_Walking);
		}
		SetActorTransform(SavedStandingTransform, false, nullptr, ETeleportType::TeleportPhysics);
		if (FirstPersonCamera)
		{
			FirstPersonCamera->SetRelativeLocation(FVector(0.0f, 0.0f, 70.0f));
		}
		return;
	}

	if (IsValid(FocusedVehicle))
	{
		SavedStandingTransform = GetActorTransform();
		SeatedVehicle = FocusedVehicle;
		bInsideVehicle = true;

		if (UCharacterMovementComponent* MoveComp = GetCharacterMovement())
		{
			MoveComp->StopMovementImmediately();
			MoveComp->DisableMovement();
		}
		SetActorEnableCollision(false);

		const FTransform SeatTransform = SeatedVehicle->GetDriverSeatWorldTransform();
		SetActorLocation(SeatTransform.GetLocation(), false, nullptr, ETeleportType::TeleportPhysics);
		if (FirstPersonCamera)
		{
			FirstPersonCamera->SetRelativeLocation(FVector::ZeroVector);
		}
		if (APlayerController* PC = Cast<APlayerController>(GetController()))
		{
			PC->SetControlRotation(SeatTransform.Rotator());
		}
	}
}

void AShowroomCharacter::OnToggleLights()
{
	AShowroomVehicleActor* Target = bInsideVehicle ? SeatedVehicle.Get() : FocusedVehicle.Get();
	if (!IsValid(Target))
	{
		return;
	}

	Target->SetLightsEnabled(!Target->AreLightsEnabled());
	if (AGarageManager* Manager = FindGarageManager())
	{
		Manager->SaveAllVehiclesToJson();
	}
}

void AShowroomCharacter::OnTogglePlacementMode()
{
	if (bInsideVehicle)
	{
		return;
	}

	if (bPlacementMode)
	{
		OnConfirmPlacement();
		return;
	}

	if (IsValid(FocusedVehicle))
	{
		bPlacementMode = true;
		MovingVehicle = FocusedVehicle;
		PlacementYaw = static_cast<float>(MovingVehicle->GetActorRotation().Yaw);
		MovingVehicle->SetActorEnableCollision(false);
	}
}

void AShowroomCharacter::OnConfirmPlacement()
{
	if (!bPlacementMode || !IsValid(MovingVehicle))
	{
		return;
	}

	MovingVehicle->SetActorEnableCollision(true);
	if (AGarageManager* Manager = FindGarageManager())
	{
		Manager->SaveVehicleFreeTransform(MovingVehicle);
	}

	bPlacementMode = false;
	MovingVehicle = nullptr;
}

void AShowroomCharacter::OnCycleSlot()
{
	if (bInsideVehicle || bPlacementMode || !IsValid(FocusedVehicle))
	{
		return;
	}

	if (AGarageManager* Manager = FindGarageManager())
	{
		Manager->CycleVehicleToNextFreeSlot(FocusedVehicle);
	}
}

void AShowroomCharacter::OnReloadGarage()
{
	if (bInsideVehicle || bPlacementMode)
	{
		return;
	}

	if (AGarageManager* Manager = FindGarageManager())
	{
		Manager->ReloadGarage();
	}
}

AGarageManager* AShowroomCharacter::FindGarageManager()
{
	if (IsValid(CachedGarageManager))
	{
		return CachedGarageManager;
	}
	CachedGarageManager = Cast<AGarageManager>(UGameplayStatics::GetActorOfClass(GetWorld(), AGarageManager::StaticClass()));
	return CachedGarageManager;
}
