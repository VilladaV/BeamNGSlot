// Copyright (c) 2026 VilladaV (BeamNGSlot). MIT License.

#pragma once

#include "CoreMinimal.h"
#include "GameFramework/HUD.h"
#include "ShowroomHUD.generated.h"

/**
 * HUD minimalista en Canvas para el showroom: mira central, estado del vehículo enfocado
 * y barra inferior de controles contextuales.
 */
UCLASS()
class SHOWROOM_API AShowroomHUD : public AHUD
{
	GENERATED_BODY()

public:
	virtual void DrawHUD() override;
};
