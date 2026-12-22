// Copyright (c) 2026 VilladaV (BeamNGSlot). MIT License.

#include "GarageSubsystem.h"
#include "Showroom.h"
#include "Dom/JsonObject.h"
#include "HAL/FileManager.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Serialization/JsonWriter.h"

namespace
{
	TSharedPtr<FJsonObject> TransformToJson(const FShowroomTransformData& Data)
	{
		TSharedPtr<FJsonObject> Root = MakeShared<FJsonObject>();

		TSharedPtr<FJsonObject> Loc = MakeShared<FJsonObject>();
		Loc->SetNumberField(TEXT("x"), Data.Location.X);
		Loc->SetNumberField(TEXT("y"), Data.Location.Y);
		Loc->SetNumberField(TEXT("z"), Data.Location.Z);
		Root->SetObjectField(TEXT("location"), Loc);

		TSharedPtr<FJsonObject> Rot = MakeShared<FJsonObject>();
		Rot->SetNumberField(TEXT("pitch"), Data.Rotation.Pitch);
		Rot->SetNumberField(TEXT("yaw"), Data.Rotation.Yaw);
		Rot->SetNumberField(TEXT("roll"), Data.Rotation.Roll);
		Root->SetObjectField(TEXT("rotation"), Rot);

		Root->SetNumberField(TEXT("scale"), Data.Scale);
		return Root;
	}

	FShowroomTransformData JsonToTransform(const TSharedPtr<FJsonObject>& Obj)
	{
		FShowroomTransformData Out;
		if (!Obj.IsValid())
		{
			return Out;
		}

		const TSharedPtr<FJsonObject>* LocPtr = nullptr;
		if (Obj->TryGetObjectField(TEXT("location"), LocPtr) && LocPtr && (*LocPtr).IsValid())
		{
			(*LocPtr)->TryGetNumberField(TEXT("x"), Out.Location.X);
			(*LocPtr)->TryGetNumberField(TEXT("y"), Out.Location.Y);
			(*LocPtr)->TryGetNumberField(TEXT("z"), Out.Location.Z);
		}

		const TSharedPtr<FJsonObject>* RotPtr = nullptr;
		if (Obj->TryGetObjectField(TEXT("rotation"), RotPtr) && RotPtr && (*RotPtr).IsValid())
		{
			(*RotPtr)->TryGetNumberField(TEXT("pitch"), Out.Rotation.Pitch);
			(*RotPtr)->TryGetNumberField(TEXT("yaw"), Out.Rotation.Yaw);
			(*RotPtr)->TryGetNumberField(TEXT("roll"), Out.Rotation.Roll);
		}

		double ScaleVal = 1.0;
		if (Obj->TryGetNumberField(TEXT("scale"), ScaleVal))
		{
			Out.Scale = static_cast<float>(FMath::Max(0.01, ScaleVal));
		}

		return Out;
	}
}

void UGarageSubsystem::Initialize(FSubsystemCollectionBase& Collection)
{
	Super::Initialize(Collection);
	GarageDataDir = ResolveGarageDataDirectory();
	UE_LOG(LogShowroom, Log, TEXT("GarageSubsystem initialized. GarageDataDir: %s"), *GarageDataDir);
	LoadGarageConfig();
}

FString UGarageSubsystem::ResolveGarageDataDirectory() const
{
	// 1. En desarrollo (repositorio): <RepoRoot>/GarageData (un nivel arriba de Showroom/)
	const FString RepoCandidate = FPaths::ConvertRelativePathToFull(FPaths::Combine(FPaths::ProjectDir(), TEXT(".."), TEXT("GarageData")));
	if (IFileManager::Get().DirectoryExists(*RepoCandidate))
	{
		return RepoCandidate;
	}

	// 2. Junto al ejecutable empaquetado: <ExeDir>/GarageData
	const FString LaunchCandidate = FPaths::ConvertRelativePathToFull(FPaths::Combine(FPaths::LaunchDir(), TEXT("GarageData")));
	if (IFileManager::Get().DirectoryExists(*LaunchCandidate))
	{
		return LaunchCandidate;
	}

	// 3. Fallback dentro del proyecto
	const FString ProjectCandidate = FPaths::ConvertRelativePathToFull(FPaths::Combine(FPaths::ProjectDir(), TEXT("GarageData")));
	IFileManager::Get().MakeDirectory(*FPaths::Combine(ProjectCandidate, TEXT("cars")), true);
	return ProjectCandidate;
}

FString UGarageSubsystem::GetGarageDataDir() const
{
	return GarageDataDir;
}

FString UGarageSubsystem::GetCarsFolderPath() const
{
	const FString FolderName = Config.CarsFolder.IsEmpty() ? TEXT("cars") : Config.CarsFolder;
	return FPaths::ConvertRelativePathToFull(FPaths::Combine(GarageDataDir, FolderName));
}

FString UGarageSubsystem::GetGarageJsonPath() const
{
	return FPaths::ConvertRelativePathToFull(FPaths::Combine(GarageDataDir, TEXT("garage.json")));
}

bool UGarageSubsystem::LoadGarageConfig()
{
	Config = FGarageConfigData();
	const FString JsonPath = GetGarageJsonPath();

	FString RawJson;
	if (!FFileHelper::LoadFileToString(RawJson, *JsonPath))
	{
		UE_LOG(LogShowroom, Warning, TEXT("garage.json no encontrado en %s. Se usará configuración inicial."), *JsonPath);
		return false;
	}

	TSharedPtr<FJsonObject> Root;
	const TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(RawJson);
	if (!FJsonSerializer::Deserialize(Reader, Root) || !Root.IsValid())
	{
		UE_LOG(LogShowroom, Error, TEXT("Error al parsear JSON en %s"), *JsonPath);
		return false;
	}

	Root->TryGetNumberField(TEXT("version"), Config.Version);
	Root->TryGetStringField(TEXT("cars_folder"), Config.CarsFolder);
	if (Config.CarsFolder.IsEmpty())
	{
		Config.CarsFolder = TEXT("cars");
	}

	const TArray<TSharedPtr<FJsonValue>>* SlotsArray = nullptr;
	if (Root->TryGetArrayField(TEXT("slots"), SlotsArray) && SlotsArray)
	{
		for (const TSharedPtr<FJsonValue>& Val : *SlotsArray)
		{
			const TSharedPtr<FJsonObject> SlotObj = Val.IsValid() ? Val->AsObject() : nullptr;
			if (!SlotObj.IsValid())
			{
				continue;
			}

			FParkingSlotData Slot;
			SlotObj->TryGetStringField(TEXT("slot_id"), Slot.SlotId);
			SlotObj->TryGetStringField(TEXT("label"), Slot.Label);
			SlotObj->TryGetStringField(TEXT("zone"), Slot.Zone);
			const TSharedPtr<FJsonObject>* TransformObj = nullptr;
			if (SlotObj->TryGetObjectField(TEXT("transform"), TransformObj) && TransformObj)
			{
				Slot.Transform = JsonToTransform(*TransformObj);
			}
			if (!Slot.SlotId.IsEmpty())
			{
				Config.Slots.Add(Slot);
			}
		}
	}

	const TArray<TSharedPtr<FJsonValue>>* VehiclesArray = nullptr;
	if (Root->TryGetArrayField(TEXT("vehicles"), VehiclesArray) && VehiclesArray)
	{
		for (const TSharedPtr<FJsonValue>& Val : *VehiclesArray)
		{
			const TSharedPtr<FJsonObject> VehObj = Val.IsValid() ? Val->AsObject() : nullptr;
			if (!VehObj.IsValid())
			{
				continue;
			}

			FVehicleEntryData Entry;
			VehObj->TryGetStringField(TEXT("id"), Entry.Id);
			VehObj->TryGetStringField(TEXT("display_name"), Entry.DisplayName);
			VehObj->TryGetStringField(TEXT("file"), Entry.File);
			VehObj->TryGetBoolField(TEXT("visible"), Entry.bVisible);

			FString ModeStr;
			if (VehObj->TryGetStringField(TEXT("placement_mode"), ModeStr) && ModeStr.Equals(TEXT("free"), ESearchCase::IgnoreCase))
			{
				Entry.PlacementMode = EShowroomPlacementMode::Free;
			}
			else
			{
				Entry.PlacementMode = EShowroomPlacementMode::Slot;
			}

			VehObj->TryGetStringField(TEXT("slot_id"), Entry.SlotId);

			const TSharedPtr<FJsonObject>* TransformObj = nullptr;
			if (VehObj->TryGetObjectField(TEXT("transform"), TransformObj) && TransformObj)
			{
				Entry.Transform = JsonToTransform(*TransformObj);
			}

			const TSharedPtr<FJsonObject>* StateObj = nullptr;
			if (VehObj->TryGetObjectField(TEXT("state"), StateObj) && StateObj && (*StateObj).IsValid())
			{
				(*StateObj)->TryGetBoolField(TEXT("lights_on"), Entry.State.bLightsOn);
				const TArray<TSharedPtr<FJsonValue>>* OpenPartsArr = nullptr;
				if ((*StateObj)->TryGetArrayField(TEXT("open_parts"), OpenPartsArr) && OpenPartsArr)
				{
					for (const TSharedPtr<FJsonValue>& PartVal : *OpenPartsArr)
					{
						if (PartVal.IsValid())
						{
							Entry.State.OpenParts.AddUnique(PartVal->AsString());
						}
					}
				}
			}

			if (!Entry.Id.IsEmpty() && !Entry.File.IsEmpty())
			{
				Config.Vehicles.Add(Entry);
			}
		}
	}

	UE_LOG(LogShowroom, Log, TEXT("garage.json cargado: %d slots, %d vehículos."), Config.Slots.Num(), Config.Vehicles.Num());
	return true;
}

bool UGarageSubsystem::SaveGarageConfig()
{
	TSharedPtr<FJsonObject> Root = MakeShared<FJsonObject>();
	Root->SetStringField(TEXT("$schema"), TEXT("./garage.schema.json"));
	Root->SetNumberField(TEXT("version"), Config.Version);
	Root->SetStringField(TEXT("cars_folder"), Config.CarsFolder.IsEmpty() ? TEXT("cars") : Config.CarsFolder);

	TArray<TSharedPtr<FJsonValue>> SlotsArray;
	for (const FParkingSlotData& Slot : Config.Slots)
	{
		TSharedPtr<FJsonObject> SlotObj = MakeShared<FJsonObject>();
		SlotObj->SetStringField(TEXT("slot_id"), Slot.SlotId);
		SlotObj->SetStringField(TEXT("label"), Slot.Label);
		SlotObj->SetStringField(TEXT("zone"), Slot.Zone);
		SlotObj->SetObjectField(TEXT("transform"), TransformToJson(Slot.Transform));
		SlotsArray.Add(MakeShared<FJsonValueObject>(SlotObj));
	}
	Root->SetArrayField(TEXT("slots"), SlotsArray);

	TArray<TSharedPtr<FJsonValue>> VehiclesArray;
	for (const FVehicleEntryData& Entry : Config.Vehicles)
	{
		TSharedPtr<FJsonObject> VehObj = MakeShared<FJsonObject>();
		VehObj->SetStringField(TEXT("id"), Entry.Id);
		VehObj->SetStringField(TEXT("display_name"), Entry.DisplayName);
		VehObj->SetStringField(TEXT("file"), Entry.File);
		VehObj->SetBoolField(TEXT("visible"), Entry.bVisible);
		VehObj->SetStringField(TEXT("placement_mode"), Entry.PlacementMode == EShowroomPlacementMode::Free ? TEXT("free") : TEXT("slot"));

		if (Entry.SlotId.IsEmpty())
		{
			VehObj->SetField(TEXT("slot_id"), MakeShared<FJsonValueNull>());
		}
		else
		{
			VehObj->SetStringField(TEXT("slot_id"), Entry.SlotId);
		}

		VehObj->SetObjectField(TEXT("transform"), TransformToJson(Entry.Transform));

		TSharedPtr<FJsonObject> StateObj = MakeShared<FJsonObject>();
		StateObj->SetBoolField(TEXT("lights_on"), Entry.State.bLightsOn);
		TArray<TSharedPtr<FJsonValue>> OpenPartsArr;
		for (const FString& Part : Entry.State.OpenParts)
		{
			OpenPartsArr.Add(MakeShared<FJsonValueString>(Part));
		}
		StateObj->SetArrayField(TEXT("open_parts"), OpenPartsArr);
		VehObj->SetObjectField(TEXT("state"), StateObj);

		VehiclesArray.Add(MakeShared<FJsonValueObject>(VehObj));
	}
	Root->SetArrayField(TEXT("vehicles"), VehiclesArray);

	FString OutputString;
	const TSharedRef<TJsonWriter<>> Writer = TJsonWriterFactory<>::Create(&OutputString);
	if (!FJsonSerializer::Serialize(Root.ToSharedRef(), Writer))
	{
		UE_LOG(LogShowroom, Error, TEXT("No se pudo serializar garage.json"));
		return false;
	}

	const FString JsonPath = GetGarageJsonPath();
	IFileManager::Get().MakeDirectory(*FPaths::GetPath(JsonPath), true);
	if (!FFileHelper::SaveStringToFile(OutputString, *JsonPath, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM))
	{
		UE_LOG(LogShowroom, Error, TEXT("No se pudo escribir %s"), *JsonPath);
		return false;
	}

	UE_LOG(LogShowroom, Log, TEXT("garage.json guardado en %s"), *JsonPath);
	return true;
}

void UGarageSubsystem::EnsureDefaultSlots(const TArray<FParkingSlotData>& FallbackSlots)
{
	if (Config.Slots.Num() == 0 && FallbackSlots.Num() > 0)
	{
		Config.Slots = FallbackSlots;
	}
}

int32 UGarageSubsystem::ScanCarsFolderAndSync()
{
	const FString CarsDir = GetCarsFolderPath();
	IFileManager::Get().MakeDirectory(*CarsDir, true);

	TArray<FString> FoundFiles;
	IFileManager::Get().FindFiles(FoundFiles, *FPaths::Combine(CarsDir, TEXT("*.glb")), true, false);
	FoundFiles.Sort();

	int32 AddedCount = 0;
	for (const FString& FileName : FoundFiles)
	{
		const bool bAlreadyRegistered = Config.Vehicles.ContainsByPredicate(
			[&FileName](const FVehicleEntryData& Item)
			{
				return Item.File.Equals(FileName, ESearchCase::IgnoreCase);
			});

		if (bAlreadyRegistered)
		{
			continue;
		}

		FVehicleEntryData NewEntry;
		NewEntry.Id = MakeSafeVehicleId(FileName);
		NewEntry.DisplayName = MakeDisplayNameFromFile(FileName);
		NewEntry.File = FileName;
		NewEntry.bVisible = true;

		const FString FreeSlot = FindFirstFreeSlotId();
		if (!FreeSlot.IsEmpty())
		{
			NewEntry.PlacementMode = EShowroomPlacementMode::Slot;
			NewEntry.SlotId = FreeSlot;
			FParkingSlotData SlotData;
			if (FindSlotById(FreeSlot, SlotData))
			{
				NewEntry.Transform = SlotData.Transform;
			}
		}
		else
		{
			// Si todos los slots están llenos, colocar en fila ordenada en modo libre
			NewEntry.PlacementMode = EShowroomPlacementMode::Free;
			NewEntry.SlotId = TEXT("");
			const int32 Index = Config.Vehicles.Num();
			NewEntry.Transform.Location = FVector(0.0, Index * 350.0, 0.0);
			NewEntry.Transform.Rotation = FRotator::ZeroRotator;
			NewEntry.Transform.Scale = 1.0f;
		}

		Config.Vehicles.Add(NewEntry);
		AddedCount++;
		UE_LOG(LogShowroom, Log, TEXT("Nuevo vehículo detectado automáticamente: %s (%s)"), *NewEntry.DisplayName, *NewEntry.File);
	}

	if (AddedCount > 0)
	{
		SaveGarageConfig();
	}

	return AddedCount;
}

bool UGarageSubsystem::FindSlotById(const FString& SlotId, FParkingSlotData& OutSlot) const
{
	for (const FParkingSlotData& Slot : Config.Slots)
	{
		if (Slot.SlotId.Equals(SlotId, ESearchCase::IgnoreCase))
		{
			OutSlot = Slot;
			return true;
		}
	}
	return false;
}

FString UGarageSubsystem::FindFirstFreeSlotId() const
{
	TSet<FString> OccupiedSlots;
	for (const FVehicleEntryData& Entry : Config.Vehicles)
	{
		if (Entry.bVisible && Entry.PlacementMode == EShowroomPlacementMode::Slot && !Entry.SlotId.IsEmpty())
		{
			OccupiedSlots.Add(Entry.SlotId.ToLower());
		}
	}

	for (const FParkingSlotData& Slot : Config.Slots)
	{
		if (!OccupiedSlots.Contains(Slot.SlotId.ToLower()))
		{
			return Slot.SlotId;
		}
	}

	return FString();
}

bool UGarageSubsystem::UpdateVehicleEntry(const FVehicleEntryData& UpdatedEntry)
{
	for (FVehicleEntryData& Existing : Config.Vehicles)
	{
		if (Existing.Id.Equals(UpdatedEntry.Id, ESearchCase::IgnoreCase))
		{
			Existing = UpdatedEntry;
			return true;
		}
	}
	return false;
}

FString UGarageSubsystem::MakeSafeVehicleId(const FString& FileName)
{
	FString Base = FPaths::GetBaseFilename(FileName);
	FString Safe;
	for (TCHAR Ch : Base)
	{
		if (FChar::IsAlnum(Ch) || Ch == TEXT('_') || Ch == TEXT('-'))
		{
			Safe.AppendChar(FChar::ToLower(Ch));
		}
		else
		{
			Safe.AppendChar(TEXT('_'));
		}
	}
	return Safe.IsEmpty() ? TEXT("vehicle") : Safe;
}

FString UGarageSubsystem::MakeDisplayNameFromFile(const FString& FileName)
{
	FString Base = FPaths::GetBaseFilename(FileName);
	Base.ReplaceInline(TEXT("_"), TEXT(" "));
	Base.ReplaceInline(TEXT("-"), TEXT(" "));
	return Base;
}
