// Copyright (c) 2026 VilladaV (BeamNGSlot). MIT License.

#include "ShowroomGameMode.h"
#include "ShowroomCharacter.h"
#include "ShowroomHUD.h"

AShowroomGameMode::AShowroomGameMode()
{
	DefaultPawnClass = AShowroomCharacter::StaticClass();
	HUDClass = AShowroomHUD::StaticClass();
}
