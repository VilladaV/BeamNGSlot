// Copyright (c) 2026 VilladaV (BeamNGSlot). MIT License.

using UnrealBuildTool;
using System.Collections.Generic;

public class ShowroomTarget : TargetRules
{
	public ShowroomTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Game;
		DefaultBuildSettings = BuildSettingsVersion.V8;
		IncludeOrderVersion = EngineIncludeOrderVersion.Unreal5_9;
		ExtraModuleNames.Add("Showroom");
	}
}
