// Copyright (c) 2026 VilladaV (BeamNGSlot). MIT License.

using UnrealBuildTool;

public class Showroom : ModuleRules
{
	public Showroom(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

		PublicDependencyModuleNames.AddRange(new string[] {
			"Core",
			"CoreUObject",
			"Engine",
			"InputCore",
			"EnhancedInput",
			"UMG",
			"Slate",
			"SlateCore",
			"Json",
			"JsonUtilities",
			"glTFRuntime"
		});

		PrivateDependencyModuleNames.AddRange(new string[] { });
	}
}
