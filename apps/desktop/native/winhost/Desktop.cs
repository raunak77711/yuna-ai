// Windows on the desktop: closing one and proving it, opening things so they are actually visible, the owner's own
// default browser, the mouse, and live window events.
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Microsoft.Win32;

namespace Yuna.WinHost;

static class Closer
{
	[DllImport("user32.dll", SetLastError = true)] static extern bool PostMessage(IntPtr hwnd, uint message, IntPtr w, IntPtr l);
	[DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr hwnd);
	const uint WM_CLOSE = 0x10, GW_ENABLEDPOPUP = 6;
	const int ERROR_ACCESS_DENIED = 5;

	/// Asks a window to close, exactly as its X button does, so the app can protect unsaved work. Never ends a process.
	/// closed=true only when the window is really gone; if the app asks something instead, the question is returned.
	public static async Task<JsonNode?> Close(long value)
	{
		var hwnd = new IntPtr(value);
		if (value == 0 || !Native.IsWindow(hwnd)) throw new UserFacing("That window isn't open any more.");
		var window = Windows.Describe(hwnd);
		if (window["title"]!.GetValue<string>() is "Program Manager" or "") throw new UserFacing("That's part of Windows itself, so I won't close it.");
		if (!PostMessage(hwnd, WM_CLOSE, IntPtr.Zero, IntPtr.Zero))
			throw new UserFacing(Marshal.GetLastWin32Error() == ERROR_ACCESS_DENIED ? "That app runs as administrator, so Windows doesn't let me close it." : "Windows wouldn't pass on the request to close it.");
		for (var i = 0; i < 40; i++)
		{
			await Task.Delay(75);
			if (!Native.IsWindow(hwnd) || !Native.IsWindowVisible(hwnd)) return new JsonObject { ["closed"] = true, ["window"] = window };
			if (i > 4 && !IsWindowEnabled(hwnd)) break; // a dialog of its own is in front of it
		}
		var popup = Native.GetWindow(hwnd, GW_ENABLEDPOPUP);
		var asking = popup != IntPtr.Zero && popup != hwnd ? popup : hwnd;
		Windows.ForceForeground(asking); // the question has to be seen
		var result = new JsonObject { ["closed"] = false, ["window"] = window };
		try { if (await Question(asking, asking != hwnd) is { } question) result["question"] = question; } catch (UserFacing) { }
		return result;
	}

	static readonly Regex Answer = new("^(save|don.?t save|yes|no|cancel|discard|ok|leave|stay|close( all)?( tabs)?)$", RegexOptions.IgnoreCase | RegexOptions.Compiled);

	static async Task<JsonObject?> Question(IntPtr hwnd, bool separateDialog)
	{
		var snapshot = (await Interface.Snapshot(new JsonObject { ["hwnd"] = hwnd.ToInt64(), ["max"] = 400 }))!.AsObject();
		static string S(JsonObject r, string key) => r[key]!.GetValue<string>();
		var rows = snapshot["elements"]!.AsArray().Select(r => r!.AsObject()).ToList();
		var buttons = rows.Where(r => S(r, "role") == "button" && Answer.IsMatch(S(r, "name").Replace("&", ""))).ToList();
		// Inside the app's own window, "Close" or "Save" alone is just its toolbar: a question always offers a way out.
		if (!separateDialog && !buttons.Any(b => Regex.IsMatch(S(b, "name"), "^(don.?t save|cancel|discard|stay)$", RegexOptions.IgnoreCase))) return null;
		if (buttons.Count == 0) return null;
		var text = string.Join(" ", rows.Where(r => S(r, "role") == "text").Select(r => S(r, "name")).Where(t => separateDialog || t.Contains('?')).Take(4));
		return new JsonObject
		{
			["text"] = Windows.Clip(text, 300),
			["hwnd"] = hwnd.ToInt64(),
			["buttons"] = new JsonArray([.. buttons.Take(6).Select(b => (JsonNode)new JsonObject { ["ref"] = S(b, "ref"), ["name"] = S(b, "name").Replace("&", "") })]),
		};
	}
}

static class Shown
{
	/// Runs something that should put a window on screen, then finds that window and brings it to the front. `hint` is
	/// expected in its title (a file or folder name); `process` limits it to one program.
	public static async Task<JsonObject> After(Action start, string hint = "", string process = "", double seconds = 10, bool front = true)
	{
		var before = Windows.TopLevel().ToDictionary(w => w.hwnd, w => w.title);
		var was = Native.GetForegroundWindow();
		start();
		var began = DateTime.UtcNow;
		var found = IntPtr.Zero;
		bool Right(Windows.Win w) => (process.Length == 0 || w.process.Equals(process, StringComparison.OrdinalIgnoreCase)) && Blocked.Of(w.hwnd) == null; // another app's new window is not this one
		bool Named(Windows.Win w) => hint.Length > 0 && w.title.Contains(hint, StringComparison.OrdinalIgnoreCase);
		while ((DateTime.UtcNow - began).TotalSeconds < seconds && found == IntPtr.Zero)
		{
			await Task.Delay(120);
			var now = Windows.TopLevel();
			var fresh = now.Where(w => !before.ContainsKey(w.hwnd) && Right(w)).ToList();
			var retitled = now.Where(w => before.TryGetValue(w.hwnd, out var old) && old != w.title && Right(w)).ToList();
			var match = fresh.FirstOrDefault(Named) ?? retitled.FirstOrDefault(Named) ?? fresh.FirstOrDefault()
				?? (process.Length > 0 ? retitled.FirstOrDefault() : null);
			// Already showing (a page or folder that was open before): nothing changes, so after a moment take its window.
			if (match == null && (DateTime.UtcNow - began).TotalSeconds > 2) match = now.FirstOrDefault(w => Named(w) && Right(w)) ?? (process.Length > 0 ? now.FirstOrDefault(Right) : null);
			found = match?.hwnd ?? IntPtr.Zero;
		}
		if (found != IntPtr.Zero) await Task.Delay(150);
		if (found != IntPtr.Zero && !Native.IsWindow(found)) found = Windows.TopLevel().FirstOrDefault(w => !before.ContainsKey(w.hwnd) && Right(w))?.hwnd ?? IntPtr.Zero; // a splash screen made way
		if (found == IntPtr.Zero) return new JsonObject { ["visible"] = false, ["foreground"] = false };
		// The window often appears before the document does: give it a moment to name what it opened.
		for (var i = 0; hint.Length > 0 && i < 20 && !Native.Title(found).Contains(hint, StringComparison.OrdinalIgnoreCase); i++) await Task.Delay(100);
		if (!front && was != IntPtr.Zero && Native.IsWindow(was)) Windows.ForceForeground(was, owners: true); // "in the background": give the focus back
		var inFront = front && Windows.ForceForeground(found);
		return new JsonObject { ["visible"] = !Native.IsIconic(found), ["foreground"] = inFront, ["window"] = Windows.Describe(found) };
	}
}

static class Browsers
{
	record Browser(string Id, string Name, string Exe);

	static string Command(RegistryKey root, string path)
	{
		using var key = root.OpenSubKey(path);
		var match = Regex.Match(key?.GetValue(null) as string ?? "", "^\\s*(?:\"([^\"]+\\.exe)\"|(\\S.*?\\.exe))", RegexOptions.IgnoreCase);
		return match.Success ? match.Groups[1].Value + match.Groups[2].Value : "";
	}

	static List<Browser> Installed()
	{
		const string clientsPath = @"SOFTWARE\Clients\StartMenuInternet";
		var list = new List<Browser>();
		foreach (var root in new[] { Registry.CurrentUser, Registry.LocalMachine })
		{
			using var clients = root.OpenSubKey(clientsPath);
			foreach (var id in clients?.GetSubKeyNames() ?? [])
			{
				using var key = clients!.OpenSubKey(id);
				var exe = Command(root, $@"{clientsPath}\{id}\shell\open\command");
				if (File.Exists(exe) && !Path.GetFileName(exe).Equals("iexplore.exe", StringComparison.OrdinalIgnoreCase) && list.All(b => !b.Exe.Equals(exe, StringComparison.OrdinalIgnoreCase)))
					list.Add(new Browser(Path.GetFileNameWithoutExtension(exe).ToLowerInvariant(), key?.GetValue(null) as string ?? id, exe));
			}
		}
		return list;
	}

	static Browser? Default()
	{
		using var choice = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice");
		var exe = choice?.GetValue("ProgId") is string id ? Command(Registry.ClassesRoot, $@"{id}\shell\open\command") : "";
		if (!File.Exists(exe)) return null;
		var name = Path.GetFileNameWithoutExtension(exe);
		return Installed().FirstOrDefault(b => b.Exe.Equals(exe, StringComparison.OrdinalIgnoreCase)) ?? new Browser(name.ToLowerInvariant(), name, exe);
	}

	static JsonObject Json(Browser b) => new() { ["id"] = b.Id, ["name"] = b.Name };

	public static JsonNode Info() => new JsonObject { ["default"] = Default() is { } d ? Json(d) : null, ["installed"] = new JsonArray([.. Installed().Select(b => (JsonNode)Json(b))]) };

	/// Opens a web address in the owner's own browser and profile: the default one, or the one they named.
	public static async Task<JsonNode?> Open(string url, string which, bool background)
	{
		if (!Uri.TryCreate(url, UriKind.Absolute, out var parsed) || parsed.Scheme is not ("http" or "https")) throw new UserFacing("I only open web addresses in the browser.");
		var wanted = which.Trim().ToLowerInvariant();
		var browser = wanted.Length == 0 ? Default() : Installed().FirstOrDefault(b => b.Id == wanted || b.Name.Contains(wanted, StringComparison.OrdinalIgnoreCase));
		if (browser == null) throw new UserFacing(wanted.Length == 0 ? "Windows has no default browser set." : $"{which} isn't installed on this computer.");
		Blocked.RefuseProgram(browser.Exe);
		var start = new ProcessStartInfo(browser.Exe) { UseShellExecute = false };
		start.ArgumentList.Add(parsed.AbsoluteUri);
		var shown = await Shown.After(() => Process.Start(start)?.Dispose(), process: browser.Id, seconds: 12, front: !background);
		shown["browser"] = Json(browser);
		return shown;
	}
}

static class Pointer
{
	[StructLayout(LayoutKind.Sequential)] struct POINT { public int X, Y; }
	[DllImport("user32.dll")] static extern bool SetCursorPos(int x, int y);
	[DllImport("user32.dll")] static extern bool GetCursorPos(out POINT point);
	[DllImport("user32.dll")] static extern IntPtr WindowFromPoint(POINT point);
	[DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);
	[DllImport("user32.dll")] static extern int GetSystemMetrics(int index);
	const uint LeftDown = 2, LeftUp = 4, RightDown = 8, RightUp = 0x10, Wheel = 0x800, SideWheel = 0x1000;
	const uint RootWindow = 2;

	public static bool Belongs(int x, int y, IntPtr window)
	{
		var at = GetAncestor(WindowFromPoint(new POINT { X = x, Y = y }), RootWindow);
		return at == window || Native.Owner(at).pid == Native.Owner(window).pid;
	}

	static void OnScreen(int x, int y)
	{
		int left = GetSystemMetrics(76), top = GetSystemMetrics(77), width = GetSystemMetrics(78), height = GetSystemMetrics(79); // all monitors together
		if (x < left || y < top || x >= left + width || y >= top + height) throw new UserFacing("That point is off the screen.");
	}

	static void Button(uint flags, int data = 0) =>
		Native.Send([new Native.INPUT { type = 0, u = new Native.InputUnion { mi = new Native.MOUSEINPUT { dwFlags = flags, mouseData = unchecked((uint)data) } } }]);

	/// Presses or scrolls on what is under the pointer now: a window can appear there while the pointer is on its way.
	static void ButtonHere(uint flags, int data = 0)
	{
		var here = Here();
		Blocked.Refuse(here);
		if (flags is LeftDown) Launcher.Refuse(here);
		GetCursorPos(out var at);
		if (flags is RightDown && Launcher.At(here, at.X, at.Y)) throw new UserFacing(Launcher.Why); // a right click pastes into a terminal, which can run it
		// Looking takes a moment: press only if the same thing is still under the pointer.
		if (!Still(here, at)) throw new UserFacing("Something moved under the pointer, so I didn't click.");
		Blocked.Refuse(here);
		Button(flags, data);
	}

	/// Where nothing may be dropped: a blocked app, or a terminal, where dropped text or a path is typed in.
	static bool NoDrop()
	{
		GetCursorPos(out var at);
		var here = Here();
		// Something that changed while being looked at is not a place to let go.
		return Blocked.Of(here) != null || Launcher.At(here, at.X, at.Y) || !Still(here, at) || Blocked.Of(here) != null;
	}

	static bool Still(IntPtr window, POINT at)
	{
		GetCursorPos(out var now);
		return now.X == at.X && now.Y == at.Y && Here() == window;
	}

	/// Ends a drag without dropping on a refused place, while the button is still down, and says truthfully how it went.
	static void CancelDrag(IntPtr source, int x, int y)
	{
		var escaped = false;
		try
		{
			// Escape goes to the front window. If that is blocked, the window the drag came from takes the front first.
			if (Blocked.Of(Native.GetForegroundWindow()) != null) Windows.ForceForeground(source);
			if (Blocked.Of(Native.GetForegroundWindow()) == null)
			{
				Native.Send([Native.Key(0x1B, false), Native.Key(0x1B, true)]);
				escaped = true;
				Thread.Sleep(80);
			}
		}
		catch (UserFacing) { } // getting away from the refused place matters more than the reason Escape failed
		Move(x, y, 0);
		// The start may be covered by now: look for somewhere in the source window that still shows.
		var area = Vision.Bounds(source);
		for (var i = 1; i < 8 && (Here() != source || NoDrop()); i++)
			for (var j = 1; j < 8 && (Here() != source || NoDrop()); j++)
				SetCursorPos(area.Left + (area.Right - area.Left) * i / 8, area.Top + (area.Bottom - area.Top) * j / 8);
		Thread.Sleep(80);
		if (Here() != source || NoDrop())
		{
			// Nowhere in the source shows. Never let go over the refused place: any other spot on any screen will do.
			int left = GetSystemMetrics(76), top = GetSystemMetrics(77), width = GetSystemMetrics(78), height = GetSystemMetrics(79);
			for (var i = 0; i < 12 && NoDrop(); i++)
				for (var j = 0; j < 12 && NoDrop(); j++)
					SetCursorPos(left + width * (2 * i + 1) / 24, top + height * (2 * j + 1) / 24);
			if (Blocked.Of(Native.GetForegroundWindow()) == null) Native.Send([Native.Key(0x1B, false), Native.Key(0x1B, true)]);
			Thread.Sleep(80);
		}
		var safe = Here() == source && !NoDrop();
		throw new UserFacing(escaped && safe ? "I can't drop things there, so I cancelled the drag." : "I can't drop things there. I tried to cancel the drag but can't be sure I did, so please check what moved.");
	}

	static IntPtr Here()
	{
		GetCursorPos(out var at);
		return GetAncestor(WindowFromPoint(at), RootWindow);
	}

	/// Moves along a straight, eased path so the pointer can be followed by eye. ms = 0 jumps.
	static void Move(int x, int y, int ms)
	{
		OnScreen(x, y);
		GetCursorPos(out var from);
		var steps = Math.Clamp(ms / 8, 1, 180);
		for (var i = 1; i < steps; i++)
		{
			var t = i / (double)steps;
			t = t * t * (3 - 2 * t);
			SetCursorPos((int)(from.X + (x - from.X) * t), (int)(from.Y + (y - from.Y) * t));
			Thread.Sleep(8);
		}
		SetCursorPos(x, y);
	}

	public static void Click(int x, int y, int ms = 160)
	{
		var under = GetAncestor(WindowFromPoint(new POINT { X = x, Y = y }), RootWindow);
		Launcher.Refuse(under);
		Blocked.Refuse(under);
		Move(x, y, ms);
		Thread.Sleep(20);
		ButtonHere(LeftDown);
		Thread.Sleep(25);
		Button(LeftUp);
	}

	static bool Aimed(JsonObject a) => a.Str("action") is "scroll" or "scroll_sideways" && a.ContainsKey("x") && a.ContainsKey("y");

	/// The top-level window at a point named in a request; without one, where the pointer is.
	public static IntPtr Under(JsonObject a, string x, string y)
	{
		GetCursorPos(out var at);
		var named = a.Str("action") is not ("scroll" or "scroll_sideways") || Aimed(a); // half a position doesn't aim a scroll
		return GetAncestor(WindowFromPoint(named ? new POINT { X = (int)a.Num(x, at.X), Y = (int)a.Num(y, at.Y) } : at), RootWindow);
	}

	public static JsonNode Act(JsonObject a)
	{
		var ms = Math.Clamp((int)a.Num("ms", 160), 0, 1500);
		GetCursorPos(out var at);
		int x = (int)a.Num("x", at.X), y = (int)a.Num("y", at.Y);
		var action = a.Str("action");
		// Scrolling with a position scrolls what is under that point (the wheel goes to the window under the pointer).
		bool aimed = Aimed(a);
		// A point found in a picture is acted on only if the window is still where, and as, it was when the picture was taken.
		if (action is "move" or "hover" or "click" or "double_click" or "right_click" || aimed) Vision.Guard(a, x, y);
		switch (action)
		{
			case "where": break;
			case "move": Move(x, y, ms); break;
			case "hover": Move(x, y, ms); Thread.Sleep(Math.Clamp((int)a.Num("hold_ms", 350), 0, 2000)); break; // controls that appear only under the pointer
			case "click": Click(x, y, ms); break;
			case "double_click": Click(x, y, ms); Thread.Sleep(60); Click(x, y, 0); break;
			case "right_click": Move(x, y, ms); ButtonHere(RightDown); Thread.Sleep(25); Button(RightUp); break;
			case "drag":
				if (!a.ContainsKey("to_x") || !a.ContainsKey("to_y")) throw new UserFacing("I need to know where to drag it to.");
				int toX = (int)a.Num("to_x"), toY = (int)a.Num("to_y");
				OnScreen(toX, toY);
				Move(x, y, ms);
				ButtonHere(LeftDown);
				var source = Here(); // the pointer hasn't moved since the press: this is what is being dragged from
				try
				{
					Thread.Sleep(80);
					Move(toX, toY, Math.Max(ms, 250));
					Thread.Sleep(80);
					if (NoDrop()) CancelDrag(source, x, y);
				}
				finally { Button(LeftUp); } // the button is never left held down
				break;
			case "scroll": if (aimed) Move(x, y, ms); ButtonHere(Wheel, (int)Math.Clamp(a.Num("amount"), -20, 20) * 120); break;
			case "scroll_sideways": if (aimed) Move(x, y, ms); ButtonHere(SideWheel, (int)Math.Clamp(a.Num("amount"), -20, 20) * 120); break;
			default: throw new UserFacing("I don't know that mouse action.");
		}
		GetCursorPos(out at);
		return new JsonObject { ["x"] = at.X, ["y"] = at.Y };
	}
}

/// Live window events, so Yuna knows what is open and in front without asking. Windows calls back only when something
/// changes; bursts are merged into one update. Titles stay on this PC.
static class Watcher
{
	delegate void WinEventProc(IntPtr hook, uint type, IntPtr hwnd, int idObject, int idChild, uint thread, uint time);
	[StructLayout(LayoutKind.Sequential)] struct MSG { public IntPtr hwnd; public uint message; public IntPtr w, l; public uint time; public int x, y, reserved; }
	[DllImport("user32.dll")] static extern IntPtr SetWinEventHook(uint min, uint max, IntPtr module, WinEventProc proc, uint pid, uint tid, uint flags);
	[DllImport("user32.dll")] static extern int GetMessage(out MSG message, IntPtr hwnd, uint min, uint max);
	[DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);
	const uint Foreground = 3, MinimizeStart = 0x16, MinimizeEnd = 0x17, Destroy = 0x8001, Hide = 0x8003, NameChange = 0x800C, Cloaked = 0x8017, Uncloaked = 0x8018;
	static WinEventProc? keep; // the callback must outlive the hook
	static Timer? timer;
	static string last = "";

	public static void Start(Action<JsonObject> emit)
	{
		timer = new Timer(_ =>
		{
			try
			{
				var state = Windows.List([]).AsObject();
				var text = state.ToJsonString();
				if (text == last) return;
				last = text;
				state["event"] = "windows";
				emit(state);
			}
			catch (Exception error) { Console.Error.WriteLine($"window events: {error.GetType().Name}"); } // the next event reports the result
		});
		new Thread(() =>
		{
			keep = (_, type, hwnd, idObject, idChild, _, _) =>
			{
				if (idObject != 0 || idChild != 0 || hwnd == IntPtr.Zero) return; // the window itself, not a part of it
				if (type is not (Foreground or Destroy) && GetAncestor(hwnd, 2) != hwnd) return; // top-level windows only
				timer.Change(180, Timeout.Infinite);
			};
			foreach (var (min, max) in new[] { (Foreground, Foreground), (MinimizeStart, MinimizeEnd), (Destroy, Hide), (NameChange, NameChange), (Cloaked, Uncloaked) })
				SetWinEventHook(min, max, IntPtr.Zero, keep, 0, 0, 2 /* out of context, skip our own process */);
			timer.Change(50, Timeout.Infinite);
			while (GetMessage(out _, IntPtr.Zero, 0, 0) > 0) { }
		}) { IsBackground = true, Name = "window events" }.Start();
	}
}
