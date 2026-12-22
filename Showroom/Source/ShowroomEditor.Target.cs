// Copyright (c) 2026 VilladaV (BeamNGSlot). MIT License.

using UnrealBuildTool;
using System.Collections.Generic;

public class ShowroomEditorTarget : TargetRules
{
	public ShowroomEditorTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Editor;
		DefaultBuildSettings = BuildSettingsVersion.V8;
		IncludeOrderVersion = EngineIncludeOrderVersion.Unreal5_9;
		ExtraModuleNames.Add("Showroom");
	}
}
