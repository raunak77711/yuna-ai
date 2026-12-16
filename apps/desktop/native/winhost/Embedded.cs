using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Interop.UIAutomationClient;

namespace Yuna.WinHost;

/// Apps that draw a web page inside a modern Windows frame (WhatsApp, new Outlook, Teams…). .NET's UI Automation can't
/// see into those; Windows' own client can. Same rows and the same rules as Interface.cs, for the actions they need.
static class Embedded
{
	sealed record Item(IUIAutomationElement Element, string Role, string Name, IntPtr Window, bool Password);
	static readonly IUIAutomation Client = new CUIAutomation8();
	static readonly Dictionary<string, List<Item>> Snapshots = [];
	static readonly Queue<string> Order = new();
	static readonly object Gate = new();
	static int counter;

	const int Name = 30005, Type = 30003, Rect = 30001, Enabled = 30010, Offscreen = 30022, Password = 30019, Focused = 30008, HasValue = 30043, Value = 30045, ReadOnly = 30046, Localized = 30004;
	static readonly Dictionary<int, string> Roles = new()
	{
		[50000] = "button", [50031] = "button", [50004] = "edit", [50003] = "combo_box", [50002] = "checkbox", [50013] = "radio", [50005] = "link", [50007] = "list_item",
		[50011] = "menu_item", [50019] = "tab", [50024] = "tree_item", [50029] = "row", [50020] = "text", [50006] = "image", [50030] = "document",
	};

	/// Only the kinds of control that make a row: the app filters before anything crosses between processes.
	static readonly IUIAutomationCondition Wanted = Client.CreateOrConditionFromArray(Roles.Keys.Select(type => Client.CreatePropertyCondition(Type, type)).ToArray());

	public static bool Suits(IntPtr hwnd) => Native.ClassOf(hwnd) == "WinUIDesktopWin32WindowClass";
	public static bool Owns(string reference) => reference.StartsWith('c');

	static T Get<T>(IUIAutomationElement e, int property, T fallback) { try { return e.GetCachedPropertyValue(property) is T value ? value : fallback; } catch (COMException) { return fallback; } }
	static string Squash(string? text, int max) => Windows.Clip(Regex.Replace(text ?? "", @"\s+", " ").Trim(), max);

	static T Try<T>(Func<T> work)
	{
		try { return work(); }
		catch (COMException) { throw new UserFacing("That window changed or closed while I was working in it."); }
	}

	public static JsonNode Snapshot(IntPtr hwnd, int max) => Try(() =>
	{
		var watch = Stopwatch.StartNew();
		var request = Client.CreateCacheRequest();
		foreach (var property in new[] { Name, Type, Rect, Enabled, Offscreen, Password, Focused, HasValue, Value, ReadOnly, Localized }) request.AddProperty(property);
		var root = Client.ElementFromHandle(hwnd);
		// The page itself, when there is one: walking the frame around it visits the same page once per layer.
		var page = root.FindFirst(TreeScope.TreeScope_Descendants, Client.CreatePropertyCondition(Type, 50030));
		var found = watch.ElapsedMilliseconds;
		var all = (page ?? root).FindAllBuildCache(TreeScope.TreeScope_Subtree, Wanted, request);
		var items = new List<Item>();
		var rows = new JsonArray();
		var seen = new HashSet<(string, string, int, int, int, int)>(); // these apps list the same page several times over
		var id = $"c{Interlocked.Increment(ref counter)}";
		string title = "", last = "";
		var truncated = false;
		for (var i = 0; i < all.Length; i++)
		{
			if (items.Count >= max) { truncated = true; break; }
			var e = all.GetElement(i);
			if (!Roles.TryGetValue(Get(e, Type, 0), out var role)) continue;
			var name = Squash(Secret.Hide(Get(e, Name, "")), 200);
			if (role == "document") { title = name; continue; }
			var rect = Get<double[]>(e, Rect, []);
			if (rect.Length < 4 || rect[2] < 1 || rect[3] < 1 || name.Length == 0 && role != "edit" || role == "text" && name == last) continue;
			last = name;
			if (!seen.Add((role, name, (int)rect[0], (int)rect[1], (int)rect[2], (int)rect[3]))) continue;
			var secret = role is "edit" or "combo_box" ? Secret.Is(e, Get(e, Password, false)) : Get(e, Password, false);
			items.Add(new Item(e, role, name, hwnd, secret));
			var row = new JsonObject { ["ref"] = $"{id}.{items.Count}", ["role"] = role, ["name"] = name, ["x"] = (int)rect[0], ["y"] = (int)rect[1], ["w"] = (int)rect[2], ["h"] = (int)rect[3] };
			if (Get(e, Localized, "") == "heading") row["heading"] = true;
			if (Get(e, Focused, false)) row["focused"] = true;
			if (!Get(e, Enabled, true)) row["disabled"] = true;
			if (Get(e, Offscreen, false)) row["offscreen"] = true;
			if (secret) row["password"] = true;
			else if (role == "edit") { row["rich"] = true; if (Get(e, HasValue, false)) row["value"] = Squash(Secret.Hide(Get(e, Value, "")), 300); }
			rows.Add(row);
		}
		lock (Gate)
		{
			Snapshots[id] = items;
			Order.Enqueue(id);
			while (Order.Count > 6) Snapshots.Remove(Order.Dequeue());
		}
		return new JsonObject { ["snapshot"] = id, ["window"] = Windows.Describe(hwnd), ["elements"] = rows, ["truncated"] = truncated, ["ms"] = watch.ElapsedMilliseconds, ["found_ms"] = found, ["visited"] = all.Length, ["app_title"] = title };
	});

	public static IntPtr WindowOf(string reference) => Resolve(reference).Window;

	static Item Resolve(string reference)
	{
		var parts = reference.Split('.');
		lock (Gate)
			if (parts.Length == 2 && Snapshots.TryGetValue(parts[0], out var items) && int.TryParse(parts[1], out var index) && index >= 1 && index <= items.Count) return items[index - 1];
		throw new UserFacing("The screen changed since I last looked. Ask me again.");
	}

	static string Read(Item item)
	{
		if (item.Password || Secret.Is(item.Element, item.Element.CurrentIsPassword != 0)) return "";
		var text = item.Element.GetCurrentPattern(10014) is IUIAutomationTextPattern t ? t.DocumentRange.GetText(20_000) : item.Element.GetCurrentPattern(10002) is IUIAutomationValuePattern v ? v.CurrentValue : "";
		return Secret.Hide(text.Replace("\uFFFC", "").Replace("\u200B", "").Trim('\n', '\r')) ?? "";
	}

	static void Click(Item item)
	{
		if (item.Element.GetCurrentPattern(10017) is IUIAutomationScrollItemPattern scroll) try { scroll.ScrollIntoView(); } catch (COMException) { }
		if (!Windows.ForceForeground(item.Window)) throw new UserFacing("Windows wouldn't bring that window to the front, so I didn't click.");
		Thread.Sleep(80);
		var r = item.Element.CurrentBoundingRectangle;
		int x = (r.left + r.right) / 2, y = (r.top + r.bottom) / 2;
		if (r.right - r.left < 1) throw new UserFacing("That control isn't showing, so I can't click it.");
		if (!Pointer.Belongs(x, y, item.Window)) throw new UserFacing("Something is covering that control, so I didn't click.");
		Pointer.Click(x, y);
	}

	[StructLayout(LayoutKind.Sequential)]
	struct GuiThread { public int Size, Flags; public IntPtr Active, Focus, Capture, Menu, MoveSize, Caret; public int Left, Top, Right, Bottom; }
	[DllImport("user32.dll")] static extern bool GetGUIThreadInfo(uint thread, ref GuiThread info);

	/// The page can call a box focused while Windows still sends the keys to the frame around the page: both must agree.
	static bool HasFocus(Item item)
	{
		if (item.Element.CurrentHasKeyboardFocus == 0) return false;
		var info = new GuiThread { Size = Marshal.SizeOf<GuiThread>() };
		return GetGUIThreadInfo(0, ref info) && info.Focus != IntPtr.Zero && Native.ClassOf(info.Focus) is var name && (name.StartsWith("Chrome_") || name.StartsWith("Intermediate D3D"));
	}

	/// A real click, as a person would: these apps draw the page themselves, and focus given any other way reaches the page
	/// but not the keyboard.
	static bool Focus(Item item)
	{
		Click(item);
		for (var i = 0; i < 10; i++)
		{
			Thread.Sleep(50);
			if (HasFocus(item)) return true;
		}
		return false;
	}

	public static JsonNode Act(JsonObject a) => Try<JsonNode>(() =>
	{
		var item = Resolve(a.Str("ref"));
		var action = a.Str("action");
		if (action is not ("read" or "focus")) Launcher.Refuse(item.Window);
		if (action != "read" && item.Element.CurrentIsEnabled == 0) throw new UserFacing($"“{item.Name}” is greyed out right now.");
		switch (action)
		{
			case "read": return new JsonObject { ["value"] = Read(item) };
			case "focus": return new JsonObject { ["done"] = true, ["verified"] = Focus(item), ["name"] = item.Name };
			case "click":
				if (item.Role == "edit") return new JsonObject { ["done"] = true, ["verified"] = Focus(item), ["name"] = item.Name };
				var invoked = item.Role is "button" or "link" or "menu_item" && item.Element.GetCurrentPattern(10000) is IUIAutomationInvokePattern;
				if (invoked) ((IUIAutomationInvokePattern)item.Element.GetCurrentPattern(10000)).Invoke(); else Click(item);
				return new JsonObject { ["done"] = true, ["method"] = invoked ? "accessibility" : "mouse", ["name"] = item.Name };
			case "set":
				if (item.Password || Secret.Is(item.Element, item.Element.CurrentIsPassword != 0)) throw new UserFacing("That's a password box. I only fill those from your saved sign-ins.");
				var value = a.Str("value");
				if (!Focus(item)) throw new UserFacing("I couldn't put the cursor in that box, so I didn't type.");
				Keys.Chord("select_all", 0);
				Thread.Sleep(40);
				Keys.Chord("delete", 0);
				Thread.Sleep(40);
				if (value.Length > 0) Typist.Characters(value, item.Window);
				Thread.Sleep(200);
				var now = Read(item);
				return new JsonObject { ["done"] = true, ["method"] = "keyboard", ["value"] = Squash(now, 400), ["verified"] = Squash(now, 20_000) == Squash(value, 20_000) };
			default: throw new UserFacing("I can't do that in this app yet.");
		}
	});
}
