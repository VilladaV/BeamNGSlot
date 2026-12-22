// Copyright (c) 2026 VilladaV (BeamNGSlot). MIT License.

#include "GarageManager.h"
#include "GarageSubsystem.h"
#include "Showroom.h"
#include "ShowroomVehicleActor.h"
#include "Engine/GameInstance.h"
#include "Engine/World.h"
#include "Misc/Paths.h"

AGarageManager::AGarageManager()
{
	PrimaryActorTick.bCanEverTick = false;
	VehicleActorClass = AShowroomVehicleActor::StaticClass();
}

void AGarageManager::BeginPlay()
{
	Super::BeginPlay();
	BuildInitialDefaultSlotsIfEmpty();
	ReloadGarage();
}

UGarageSubsystem* AGarageManager::GetGarageSubsystem() const
{
	if (UGameInstance* GI = GetGameInstance())
	{
		return GI->GetSubsystem<UGarageSubsystem>();
	}
	return nullptr;
}

void AGarageManager::BuildInitialDefaultSlotsIfEmpty()
{
	if (DefaultSlots.Num() > 0)
	{
		return;
	}

	// 6 slots de concesionario en dos filas limpias (unidades en cm)
	const float RowX[2] = { 300.0f, -350.0f };
	const float ColY[3] = { -400.0f, 0.0f, 400.0f };
	int32 SlotNum = 1;

	for (int32 r = 0; r < 2; ++r)
	{
		for (int32 c = 0; c < 3; ++c)
		{
			FParkingSlotData Slot;
			Slot.SlotId = FString::Printf(TEXT("slot_%02d"), SlotNum);
			Slot.Label = FString::Printf(TEXT("Slot %02d"), SlotNum);
			Slot.Zone = (r == 0) ? TEXT("showroom_front") : TEXT("showroom_rear");
			Slot.Transform.Location = FVector(RowX[r], ColY[c], 0.0);
			Slot.Transform.Rotation = FRotator(0.0, (r == 0) ? 180.0 : 0.0, 0.0);
			Slot.Transform.Scale = 1.0f;
			DefaultSlots.Add(Slot);
			SlotNum++;
		}
	}
}

int32 AGarageManager::ReloadGarage()
{
	UGarageSubsystem* Subsystem = GetGarageSubsystem();
	if (!Subsystem)
	{
		UE_LOG(LogShowroom, Error, TEXT("GarageManager: UGarageSubsystem no disponible."));
		return 0;
	}

	Subsystem->LoadGarageConfig();
	Subsystem->EnsureDefaultSlots(DefaultSlots);
	Subsystem->ScanCarsFolderAndSync();

	// Limpiar vehículos previos antes de reinstanciar
	for (TPair<FString, TObjectPtr<AShowroomVehicleActor>>& Pair : SpawnedVehicles)
	{
		if (IsValid(Pair.Value))
		{
			Pair.Value->Destroy();
		}
	}
	SpawnedVehicles.Empty();

	const FGarageConfigData& Config = Subsystem->GetConfig();
	int32 SpawnedCount = 0;
	for (const FVehicleEntryData& Entry : Config.Vehicles)
	{
		if (!Entry.bVisible)
		{
			continue;
		}
		if (AShowroomVehicleActor* Vehicle = SpawnVehicleForEntry(Entry))
		{
			SpawnedVehicles.Add(Entry.Id, Vehicle);
			SpawnedCount++;
		}
	}

	UE_LOG(LogShowroom, Log, TEXT("GarageManager: %d vehículo(s) cargados desde %s"), SpawnedCount, *Subsystem->GetCarsFolderPath());
	return SpawnedCount;
}

AShowroomVehicleActor* AGarageManager::SpawnVehicleForEntry(const FVehicleEntryData& Entry)
{
	UGarageSubsystem* Subsystem = GetGarageSubsystem();
	UWorld* World = GetWorld();
	if (!Subsystem || !World)
	{
		return nullptr;
	}

	const FString GlbPath = FPaths::Combine(Subsystem->GetCarsFolderPath(), Entry.File);
	if (!FPaths::FileExists(GlbPath))
	{
		UE_LOG(LogShowroom, Warning, TEXT("Archivo .glb no encontrado para '%s': %s"), *Entry.Id, *GlbPath);
		return nullptr;
	}

	const FTransform SpawnTransform = ResolveTransformForEntry(Entry, Subsystem);
	UClass* ClassToSpawn = VehicleActorClass ? VehicleActorClass.Get() : AShowroomVehicleActor::StaticClass();

	FActorSpawnParameters Params;
	Params.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
	Params.Owner = this;

	AShowroomVehicleActor* Vehicle = World->SpawnActor<AShowroomVehicleActor>(ClassToSpawn, SpawnTransform, Params);
	if (Vehicle)
	{
		Vehicle->LoadVehicleFromEntry(Entry, GlbPath, MaterialOverrides);
	}
	return Vehicle;
}

FTransform AGarageManager::ResolveTransformForEntry(const FVehicleEntryData& Entry, const UGarageSubsystem* Subsystem) const
{
	if (Entry.PlacementMode == EShowroomPlacementMode::Slot && !Entry.SlotId.IsEmpty() && Subsystem)
	{
		FParkingSlotData SlotData;
		if (Subsystem->FindSlotById(Entry.SlotId, SlotData))
		{
			return SlotData.Transform.ToTransform();
		}
	}
	return Entry.Transform.ToTransform();
}

bool AGarageManager::MoveVehicleToSlot(const FString& VehicleId, const FString& SlotId)
{
	UGarageSubsystem* Subsystem = GetGarageSubsystem();
	TObjectPtr<AShowroomVehicleActor>* FoundPtr = SpawnedVehicles.Find(VehicleId);
	if (!Subsystem || !FoundPtr || !IsValid(*FoundPtr))
	{
		return false;
	}

	FParkingSlotData SlotData;
	if (!Subsystem->FindSlotById(SlotId, SlotData))
	{
		return false;
	}

	AShowroomVehicleActor* Vehicle = *FoundPtr;
	Vehicle->SetActorTransform(SlotData.Transform.ToTransform(), false, nullptr, ETeleportType::TeleportPhysics);
	Vehicle->EntryData.PlacementMode = EShowroomPlacementMode::Slot;
	Vehicle->EntryData.SlotId = SlotData.SlotId;
	Vehicle->EntryData.Transform = SlotData.Transform;

	Subsystem->UpdateVehicleEntry(Vehicle->GetCurrentEntryData());
	return Subsystem->SaveGarageConfig();
}

bool AGarageManager::CycleVehicleToNextFreeSlot(AShowroomVehicleActor* Vehicle)
{
	UGarageSubsystem* Subsystem = GetGarageSubsystem();
	if (!Subsystem || !IsValid(Vehicle))
	{
		return false;
	}

	const TArray<FParkingSlotData>& Slots = Subsystem->GetConfig().Slots;
	if (Slots.Num() == 0)
	{
		return false;
	}

	// Construir conjunto de slots ocupados por OTROS vehículos
	TSet<FString> OccupiedByOthers;
	for (const TPair<FString, TObjectPtr<AShowroomVehicleActor>>& Pair : SpawnedVehicles)
	{
		if (IsValid(Pair.Value) && Pair.Value != Vehicle &&
			Pair.Value->EntryData.PlacementMode == EShowroomPlacementMode::Slot &&
			!Pair.Value->EntryData.SlotId.IsEmpty())
		{
			OccupiedByOthers.Add(Pair.Value->EntryData.SlotId.ToLower());
		}
	}

	int32 StartIndex = 0;
	for (int32 i = 0; i < Slots.Num(); ++i)
	{
		if (Slots[i].SlotId.Equals(Vehicle->EntryData.SlotId, ESearchCase::IgnoreCase))
		{
			StartIndex = (i + 1) % Slots.Num();
			break;
		}
	}

	for (int32 Offset = 0; Offset < Slots.Num(); ++Offset)
	{
		const int32 Idx = (StartIndex + Offset) % Slots.Num();
		const FParkingSlotData& Candidate = Slots[Idx];
		if (!OccupiedByOthers.Contains(Candidate.SlotId.ToLower()))
		{
			return MoveVehicleToSlot(Vehicle->EntryData.Id, Candidate.SlotId);
		}
	}

	return false;
}

bool AGarageManager::SaveVehicleFreeTransform(AShowroomVehicleActor* Vehicle)
{
	UGarageSubsystem* Subsystem = GetGarageSubsystem();
	if (!Subsystem || !IsValid(Vehicle))
	{
		return false;
	}

	Vehicle->EntryData.PlacementMode = EShowroomPlacementMode::Free;
	Vehicle->EntryData.SlotId = TEXT("");
	Subsystem->UpdateVehicleEntry(Vehicle->GetCurrentEntryData());
	return Subsystem->SaveGarageConfig();
}

bool AGarageManager::SaveAllVehiclesToJson()
{
	UGarageSubsystem* Subsystem = GetGarageSubsystem();
	if (!Subsystem)
	{
		return false;
	}

	for (const TPair<FString, TObjectPtr<AShowroomVehicleActor>>& Pair : SpawnedVehicles)
	{
		if (IsValid(Pair.Value))
		{
			Subsystem->UpdateVehicleEntry(Pair.Value->GetCurrentEntryData());
		}
	}
	return Subsystem->SaveGarageConfig();
}
