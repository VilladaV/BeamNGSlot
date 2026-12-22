// Copyright (c) 2026 VilladaV (BeamNGSlot). MIT License.

#include "ShowroomVehicleActor.h"
#include "Showroom.h"
#include "Components/StaticMeshComponent.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "glTFRuntimeFunctionLibrary.h"

AShowroomVehicleActor::AShowroomVehicleActor()
{
	PrimaryActorTick.bCanEverTick = true;

	VehicleRoot = CreateDefaultSubobject<USceneComponent>(TEXT("VehicleRoot"));
	SetRootComponent(VehicleRoot);
}

void AShowroomVehicleActor::Tick(float DeltaTime)
{
	Super::Tick(DeltaTime);

	for (TPair<FName, FArticulatedPartState>& Pair : ArticulatedParts)
	{
		FArticulatedPartState& State = Pair.Value;
		if (!IsValid(State.PivotComponent))
		{
			continue;
		}

		const float TargetAlpha = State.bIsOpen ? 1.0f : 0.0f;
		if (FMath::IsNearlyEqual(State.CurrentAlpha, TargetAlpha, 0.001f))
		{
			continue;
		}

		State.CurrentAlpha = FMath::FInterpTo(State.CurrentAlpha, TargetAlpha, DeltaTime, HingeInterpSpeed);
		const FRotator NewRelRot = State.ClosedRelativeRotation + (State.OpenRotationOffset * State.CurrentAlpha);
		State.PivotComponent->SetRelativeRotation(NewRelRot);
	}
}

void AShowroomVehicleActor::LoadVehicleFromEntry(const FVehicleEntryData& InEntry, const FString& AbsoluteGlbPath, const FShowroomMaterialOverrides& InOverrides)
{
	EntryData = InEntry;
	SourceGlbPath = AbsoluteGlbPath;
	MaterialOverrides = InOverrides;
	bLightsOn = InEntry.State.bLightsOn;
	bIsLoaded = false;

	FglTFRuntimeConfig LoaderConfig;
	LoaderConfig.TransformBaseType = EglTFRuntimeTransformBaseType::Default;
	LoaderConfig.SceneScale = 100.0f;
	LoaderConfig.bAllowExternalFiles = true;

	FglTFRuntimeHttpResponse Callback;
	Callback.BindDynamic(this, &AShowroomVehicleActor::HandleGlTFAssetLoaded);

	UE_LOG(LogShowroom, Log, TEXT("Cargando vehículo .glb async: %s"), *AbsoluteGlbPath);
	UglTFRuntimeFunctionLibrary::glTFLoadAssetFromFilenameAsync(AbsoluteGlbPath, false, LoaderConfig, Callback);
}

void AShowroomVehicleActor::HandleGlTFAssetLoaded(UglTFRuntimeAsset* LoadedAsset)
{
	if (!IsValid(LoadedAsset))
	{
		UE_LOG(LogShowroom, Error, TEXT("Fallo al cargar archivo .glb: %s"), *SourceGlbPath);
		return;
	}

	RuntimeAsset = LoadedAsset;
	BuildSceneFromAsset(LoadedAsset);

	// Restaurar estado guardado (partes abiertas y luces)
	for (const FString& OpenPartName : EntryData.State.OpenParts)
	{
		SetPartOpen(FName(*OpenPartName), true);
	}
	SetLightsEnabled(bLightsOn);

	bIsLoaded = true;
	UE_LOG(LogShowroom, Log, TEXT("Vehículo '%s' listo. Partes articuladas: %d | SEAT_DRIVER: %s"),
		*EntryData.DisplayName,
		ArticulatedParts.Num(),
		DriverSeatAnchor ? TEXT("OK") : TEXT("Fallback"));

	OnVehicleLoaded.Broadcast(this);
}

void AShowroomVehicleActor::BuildSceneFromAsset(UglTFRuntimeAsset* LoadedAsset)
{
	ArticulatedParts.Empty();
	EmissiveLightMaterials.Empty();
	DriverSeatAnchor = nullptr;

	FglTFRuntimeScene DefaultScene;
	if (LoadedAsset->GetDefaultScene(DefaultScene))
	{
		for (int32 RootNodeIdx : DefaultScene.RootNodesIndices)
		{
			BuildNodeRecursive(LoadedAsset, RootNodeIdx, VehicleRoot);
		}
	}
	else
	{
		TArray<FglTFRuntimeNode> AllNodes = LoadedAsset->GetNodes();
		for (const FglTFRuntimeNode& Node : AllNodes)
		{
			if (Node.ParentIndex == INDEX_NONE)
			{
				BuildNodeRecursive(LoadedAsset, Node.Index, VehicleRoot);
			}
		}
	}
}

void AShowroomVehicleActor::BuildNodeRecursive(UglTFRuntimeAsset* LoadedAsset, int32 NodeIndex, USceneComponent* ParentComp)
{
	FglTFRuntimeNode Node;
	if (!LoadedAsset->GetNode(NodeIndex, Node))
	{
		return;
	}

	FName DetectedTag = NAME_None;
	const EShowroomPartType PartType = DetectPartTypeFromName(Node.Name, DetectedTag);
	const bool bIsInteractable = (PartType != EShowroomPartType::Unknown);
	const bool bIsDriverSeat = Node.Name.Contains(TEXT("SEAT_DRIVER"), ESearchCase::IgnoreCase);

	USceneComponent* NodeComponent = nullptr;

	if (Node.MeshIndex != INDEX_NONE)
	{
		const FName CompName = MakeUniqueObjectName(this, UStaticMeshComponent::StaticClass(), *Node.Name);
		UStaticMeshComponent* MeshComp = NewObject<UStaticMeshComponent>(this, CompName);

		FglTFRuntimeStaticMeshConfig MeshConfig;
		MeshConfig.bBuildSimpleCollision = true;
		MeshConfig.bBuildComplexCollision = bIsInteractable;
		MeshConfig.bAllowCPUAccess = bIsInteractable;
		MeshConfig.Outer = MeshComp;
		MeshConfig.CollisionComplexity = bIsInteractable ? ECollisionTraceFlag::CTF_UseComplexAsSimple : ECollisionTraceFlag::CTF_UseDefault;
		MeshConfig.MaterialsConfig.bGeneratesMipMaps = true;
		MeshConfig.MaterialsConfig.bLoadMipMaps = true;

		if (UStaticMesh* LoadedMesh = LoadedAsset->LoadStaticMesh(Node.MeshIndex, MeshConfig))
		{
			MeshComp->SetStaticMesh(LoadedMesh);
			MeshComp->SetMobility(EComponentMobility::Movable);
			MeshComp->SetCollisionEnabled(ECollisionEnabled::QueryAndPhysics);
			MeshComp->SetCollisionResponseToAllChannels(ECollisionResponse::ECR_Block);
			MeshComp->SetupAttachment(ParentComp);
			MeshComp->SetRelativeTransform(Node.Transform);
			MeshComp->RegisterComponent();

			if (bIsInteractable)
			{
				MeshComp->ComponentTags.AddUnique(DetectedTag);
			}

			ApplyMaterialOverridesToMesh(MeshComp);
			NodeComponent = MeshComp;
		}
	}

	if (!NodeComponent)
	{
		const FName CompName = MakeUniqueObjectName(this, USceneComponent::StaticClass(), *Node.Name);
		USceneComponent* SceneComp = NewObject<USceneComponent>(this, CompName);
		SceneComp->SetMobility(EComponentMobility::Movable);
		SceneComp->SetupAttachment(ParentComp);
		SceneComp->SetRelativeTransform(Node.Transform);
		SceneComp->RegisterComponent();
		NodeComponent = SceneComp;
	}

	if (bIsDriverSeat && !DriverSeatAnchor)
	{
		DriverSeatAnchor = NodeComponent;
	}

	if (bIsInteractable && !ArticulatedParts.Contains(DetectedTag))
	{
		FArticulatedPartState State;
		State.PartTag = DetectedTag;
		State.PartType = PartType;
		State.PivotComponent = NodeComponent;
		State.ClosedRelativeRotation = NodeComponent->GetRelativeRotation();
		State.OpenRotationOffset = GetOpenRotationOffsetForType(PartType);
		State.bIsOpen = false;
		State.CurrentAlpha = 0.0f;
		ArticulatedParts.Add(DetectedTag, State);
	}

	for (int32 ChildIdx : Node.ChildrenIndices)
	{
		BuildNodeRecursive(LoadedAsset, ChildIdx, NodeComponent);
	}
}

void AShowroomVehicleActor::ApplyMaterialOverridesToMesh(UStaticMeshComponent* MeshComp)
{
	if (!IsValid(MeshComp))
	{
		return;
	}

	const TArray<FName> SlotNames = MeshComp->GetMaterialSlotNames();
	for (int32 Index = 0; Index < SlotNames.Num(); ++Index)
	{
		const FString LowerSlot = SlotNames[Index].ToString().ToLower();
		UMaterialInterface* OriginalMat = MeshComp->GetMaterial(Index);
		UMaterialInterface* OverrideMaster = nullptr;
		bool bIsLightSlot = false;

		if (LowerSlot.Contains(TEXT("invis")) || LowerSlot.Contains(TEXT("dmg")) || LowerSlot.Contains(TEXT("anchor")))
		{
			continue;
		}

		if (LowerSlot.Contains(TEXT("glass")) || LowerSlot.Contains(TEXT("window")) || LowerSlot.Contains(TEXT("windshield")))
		{
			OverrideMaster = MaterialOverrides.GlassMaterial;
		}
		else if (LowerSlot.Contains(TEXT("light")) || LowerSlot.Contains(TEXT("headlight")) || LowerSlot.Contains(TEXT("taillight")) || LowerSlot.Contains(TEXT("signal")))
		{
			OverrideMaster = MaterialOverrides.EmissiveLightMaterial;
			bIsLightSlot = true;
		}
		else if (LowerSlot.Contains(TEXT("chrome")) && !LowerSlot.Contains(TEXT("wheel")) && !LowerSlot.Contains(TEXT("black")))
		{
			OverrideMaster = MaterialOverrides.ChromeMaterial;
		}
		else if (LowerSlot.Contains(TEXT("tire")) || LowerSlot.Contains(TEXT("tyre")) || LowerSlot.Contains(TEXT("rubber")))
		{
			OverrideMaster = MaterialOverrides.RubberMaterial;
		}
		else if (LowerSlot.Contains(TEXT("paint")) || LowerSlot.Contains(TEXT("carpaint")))
		{
			OverrideMaster = MaterialOverrides.CarPaintMaterial;
		}

		if (OverrideMaster)
		{
			UMaterialInstanceDynamic* MID = UMaterialInstanceDynamic::Create(OverrideMaster, this);
			if (MID)
			{
				// Preservar color y textura base del glTF original cuando el Master Material expone esos parámetros
				if (OriginalMat)
				{
					FLinearColor BaseColor(0.8f, 0.8f, 0.8f, 1.0f);
					if (OriginalMat->GetVectorParameterValue(FMaterialParameterInfo(TEXT("baseColorFactor")), BaseColor))
					{
						MID->SetVectorParameterValue(TEXT("BaseColor"), BaseColor);
					}
					UTexture* BaseTex = nullptr;
					if (OriginalMat->GetTextureParameterValue(FMaterialParameterInfo(TEXT("baseColorTexture")), BaseTex) && BaseTex)
					{
						MID->SetTextureParameterValue(TEXT("BaseColorTexture"), BaseTex);
						MID->SetScalarParameterValue(TEXT("UseBaseColorTexture"), 1.0f);
					}
				}
				MeshComp->SetMaterial(Index, MID);
				if (bIsLightSlot)
				{
					EmissiveLightMaterials.Add(MID);
				}
			}
		}
		else if (bIsLightSlot && OriginalMat)
		{
			if (UMaterialInstanceDynamic* DynamicOrig = MeshComp->CreateDynamicMaterialInstance(Index, OriginalMat))
			{
				EmissiveLightMaterials.Add(DynamicOrig);
			}
		}
	}
}

EShowroomPartType AShowroomVehicleActor::DetectPartTypeFromName(const FString& NodeName, FName& OutTag)
{
	const FString Upper = NodeName.ToUpper();
	if (Upper.StartsWith(TEXT("DOOR_FL"))) { OutTag = TEXT("DOOR_FL"); return EShowroomPartType::DoorFL; }
	if (Upper.StartsWith(TEXT("DOOR_FR"))) { OutTag = TEXT("DOOR_FR"); return EShowroomPartType::DoorFR; }
	if (Upper.StartsWith(TEXT("DOOR_RL"))) { OutTag = TEXT("DOOR_RL"); return EShowroomPartType::DoorRL; }
	if (Upper.StartsWith(TEXT("DOOR_RR"))) { OutTag = TEXT("DOOR_RR"); return EShowroomPartType::DoorRR; }
	if (Upper.StartsWith(TEXT("HOOD")))    { OutTag = TEXT("HOOD");    return EShowroomPartType::Hood; }
	if (Upper.StartsWith(TEXT("TRUNK")))   { OutTag = TEXT("TRUNK");   return EShowroomPartType::Trunk; }

	OutTag = NAME_None;
	return EShowroomPartType::Unknown;
}

FRotator AShowroomVehicleActor::GetOpenRotationOffsetForType(EShowroomPartType PartType) const
{
	// En Unreal (+X Forward, +Y Right, +Z Up, sistema mano izquierda):
	// - Puerta delantera-izquierda (extiende hacia -X): +Yaw la abre hacia afuera (-Y).
	// - Puerta delantera-derecha (extiende hacia -X): -Yaw la abre hacia afuera (+Y).
	// - Capó (bisagra trasera, extiende hacia +X): +Pitch lo levanta hacia +Z.
	// - Baúl/Portón (bisagra superior, extiende hacia -X/-Z): -Pitch lo levanta hacia +Z.
	switch (PartType)
	{
	case EShowroomPartType::DoorFL:
	case EShowroomPartType::DoorRL:
		return FRotator(0.0, DoorOpenAngleDeg, 0.0);
	case EShowroomPartType::DoorFR:
	case EShowroomPartType::DoorRR:
		return FRotator(0.0, -DoorOpenAngleDeg, 0.0);
	case EShowroomPartType::Hood:
		return FRotator(HoodOpenAngleDeg, 0.0, 0.0);
	case EShowroomPartType::Trunk:
		return FRotator(-TrunkOpenAngleDeg, 0.0, 0.0);
	default:
		return FRotator::ZeroRotator;
	}
}

bool AShowroomVehicleActor::TogglePart(FName PartTag)
{
	if (FArticulatedPartState* State = ArticulatedParts.Find(PartTag))
	{
		State->bIsOpen = !State->bIsOpen;
		return true;
	}
	return false;
}

bool AShowroomVehicleActor::SetPartOpen(FName PartTag, bool bOpen)
{
	if (FArticulatedPartState* State = ArticulatedParts.Find(PartTag))
	{
		State->bIsOpen = bOpen;
		return true;
	}
	return false;
}

FName AShowroomVehicleActor::FindPartTagForComponent(const UPrimitiveComponent* HitComponent) const
{
	const USceneComponent* Current = HitComponent;
	while (Current)
	{
		for (const FName& Tag : Current->ComponentTags)
		{
			if (ArticulatedParts.Contains(Tag))
			{
				return Tag;
			}
		}
		for (const TPair<FName, FArticulatedPartState>& Pair : ArticulatedParts)
		{
			if (Pair.Value.PivotComponent == Current)
			{
				return Pair.Key;
			}
		}
		Current = Current->GetAttachParent();
	}
	return NAME_None;
}

void AShowroomVehicleActor::SetLightsEnabled(bool bEnabled)
{
	bLightsOn = bEnabled;
	const float Intensity = bLightsOn ? HeadlightEmissiveIntensity : 0.0f;
	for (UMaterialInstanceDynamic* MID : EmissiveLightMaterials)
	{
		if (IsValid(MID))
		{
			MID->SetScalarParameterValue(TEXT("EmissiveIntensity"), Intensity);
			MID->SetVectorParameterValue(TEXT("emissiveFactor"), bLightsOn ? FLinearColor(1.0f, 0.95f, 0.85f, 1.0f) * Intensity : FLinearColor::Black);
		}
	}
}

FTransform AShowroomVehicleActor::GetDriverSeatWorldTransform() const
{
	if (IsValid(DriverSeatAnchor))
	{
		return DriverSeatAnchor->GetComponentTransform();
	}

	// Respaldo dentro del centro aproximado del habitáculo si el .glb aún no define SEAT_DRIVER
	const FVector FallbackLocal(0.0, -38.0, 115.0);
	return FTransform(GetActorRotation(), GetActorTransform().TransformPosition(FallbackLocal), FVector::OneVector);
}

FVehicleEntryData AShowroomVehicleActor::GetCurrentEntryData() const
{
	FVehicleEntryData Out = EntryData;
	Out.Transform = FShowroomTransformData::FromTransform(GetActorTransform());
	Out.State.bLightsOn = bLightsOn;
	Out.State.OpenParts.Empty();
	for (const TPair<FName, FArticulatedPartState>& Pair : ArticulatedParts)
	{
		if (Pair.Value.bIsOpen)
		{
			Out.State.OpenParts.Add(Pair.Key.ToString());
		}
	}
	return Out;
}
