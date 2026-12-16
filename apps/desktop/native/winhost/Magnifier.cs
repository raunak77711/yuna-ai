using System.Diagnostics;
using System.Text.Json.Nodes;
using Microsoft.Win32;

namespace Yuna.WinHost;

/// Windows' own Magnifier, driven through the settings it watches. Nothing here draws or captures the screen.
static class Magnifier
{
	const string Key = @"Software\Microsoft\ScreenMagnifier";
	static readonly Dictionary<string, int> Modes = new() { ["docked"] = 1, ["full_screen"] = 2, ["lens"] = 3 };

	static bool Running() { var all = Process.GetProcessesByName("Magnify"); foreach (var p in all) p.Dispose(); return all.Length > 0; }

	static JsonObject State()
	{
		using var key = Registry.CurrentUser.OpenSubKey(Key);
		int Read(string name, int fallback) => key?.GetValue(name) is int value ? value : fallback;
		return new JsonObject
		{
			["on"] = Running(), ["level"] = Read("Magnification", 200), ["inverted"] = Read("Invert", 0) == 1,
			["view"] = Modes.FirstOrDefault(m => m.Value == Read("MagnificationMode", 2)).Key ?? "full_screen",
			["follows_focus"] = Read("FollowFocus", 0) == 1, ["follows_mouse"] = Read("FollowMouse", 1) == 1,
		};
	}

	public static async Task<JsonNode?> Set(JsonObject a)
	{
		using (var key = Registry.CurrentUser.CreateSubKey(Key))
		{
			if (a["level"] is not null) key.SetValue("Magnification", (int)Math.Clamp(a.Num("level"), 100, 1600), RegistryValueKind.DWord);
			if (a["inverted"] is not null) key.SetValue("Invert", a.Bool("inverted") ? 1 : 0, RegistryValueKind.DWord);
			if (Modes.TryGetValue(a.Str("view"), out var mode)) key.SetValue("MagnificationMode", mode, RegistryValueKind.DWord);
			if (a.Str("follow") is "mouse" or "focus" or "both" && a.Str("follow") is var follow)
			{
				key.SetValue("FollowMouse", follow != "focus" ? 1 : 0, RegistryValueKind.DWord);
				key.SetValue("FollowFocus", follow != "mouse" ? 1 : 0, RegistryValueKind.DWord);
				key.SetValue("FollowCaret", follow != "mouse" ? 1 : 0, RegistryValueKind.DWord);
			}
		}
		if (a["on"] is not null && a.Bool("on") != Running())
		{
			if (a.Bool("on")) Process.Start(new ProcessStartInfo("magnify.exe") { UseShellExecute = true })?.Dispose();
			// Win+Esc: Magnifier runs above normal apps, so it can't be closed as a process. One just started isn't listening
			// yet, so the keys are pressed again while it is still there.
			for (var i = 0; i < 40 && a.Bool("on") != Running(); i++)
			{
				if (!a.Bool("on") && i % 8 == 0) Keys.Chord("magnifier_off", 0);
				await Task.Delay(120);
			}
		}
		return State();
	}
}
