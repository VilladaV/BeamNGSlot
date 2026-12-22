// Copyright (c) 2026 VilladaV (BeamNGSlot). MIT License.

#include "ShowroomHUD.h"
#include "ShowroomCharacter.h"
#include "Engine/Canvas.h"
#include "Engine/Engine.h"

void AShowroomHUD::DrawHUD()
{
	Super::DrawHUD();

	if (!Canvas)
	{
		return;
	}

	const float CenterX = Canvas->ClipX * 0.5f;
	const float CenterY = Canvas->ClipY * 0.5f;

	// Mira central minimalista
	const FLinearColor CrossColor(1.0f, 1.0f, 1.0f, 0.85f);
	DrawRect(CrossColor, CenterX - 2.0f, CenterY - 2.0f, 4.0f, 4.0f);

	const AShowroomCharacter* ShowroomChar = Cast<AShowroomCharacter>(GetOwningPawn());
	if (!ShowroomChar)
	{
		return;
	}

	UFont* Font = GEngine ? GEngine->GetMediumFont() : nullptr;
	const FString StatusText = ShowroomChar->GetHudStatusText();
	const FString PromptText = ShowroomChar->GetHudPromptText();

	// Panel inferior semitransparente
	const float BarHeight = 68.0f;
	const float BarY = Canvas->ClipY - BarHeight - 24.0f;
	const float BarWidth = FMath::Min(Canvas->ClipX - 60.0f, 920.0f);
	const float BarX = (Canvas->ClipX - BarWidth) * 0.5f;

	DrawRect(FLinearColor(0.02f, 0.03f, 0.05f, 0.72f), BarX, BarY, BarWidth, BarHeight);

	if (Font)
	{
		DrawText(StatusText, FLinearColor(0.95f, 0.97f, 1.0f, 1.0f), BarX + 18.0f, BarY + 12.0f, Font, 1.15f, false);
		DrawText(PromptText, FLinearColor(0.75f, 0.84f, 0.95f, 1.0f), BarX + 18.0f, BarY + 38.0f, Font, 0.95f, false);
	}
}
