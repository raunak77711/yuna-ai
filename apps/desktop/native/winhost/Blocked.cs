// Apps the owner told Yuna to leave alone (Settings → Permissions). The shell sends the list with every request, outside
// the arguments the agent chooses, and it is checked here because only here is the real target known: which window a
// control belongs to, what is under the pointer, what is in front, which program opens a file.
//
// An app is one of two things: "exe:spotify" (a program, by its file name) or "app:<AppUserModelID>" (a Store app or a
// web app installed from a browser, which share a program with others).
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace Yuna.WinHost;

static class Blocked
{
	static volatile Dictionary<string, string> names = new(StringComparer.OrdinalIgnoreCase); // id -> the name the owner knows

	public static bool Any => names.Count > 0;

	public static void Set(JsonNode? list)
	{
		if (list is not JsonArray array) return; // not sent: keep what was set
		var next = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
		foreach (var item in array.OfType<JsonObject>()) if (item.Str("id") is { Length: > 4 } id) next[id] = item.Str("name") is { Length: > 0 } name ? name : id[4..];
		names = next;
	}

	/// The list as it was when the helper was started, so nothing is reported before the first request brings it.
	public static void SetFromEnvironment()
	{
		try { if (Environment.GetEnvironmentVariable("YUNA_BLOCKED_APPS") is { Length: > 0 } text) Set(JsonNode.Parse(text)); } catch (JsonException) { }
	}

	static UserFacing Why(string name) => new($"{name} is blocked in Settings, Permissions, so I left it alone.");
	static string? Name(params IEnumerable<string> ids) { var now = names; return ids.Select(id => now.GetValueOrDefault(id)).FirstOrDefault(name => name != null); }

	// ---------------------------------------------------------------- windows

	[DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);
	const uint RootOwner = 3;

	static IEnumerable<string> IdsOf(IntPtr hwnd)
	{
		var (pid, process) = Native.Owner(hwnd);
		yield return "exe:" + process;
		if (!names.Keys.Any(id => id.StartsWith("app:", StringComparison.OrdinalIgnoreCase))) yield break;
		yield return "app:" + WindowAppId(hwnd); // also right for Store apps, whose windows belong to a shared frame program
		yield return "app:" + Windows.StoreAppId(pid);
	}

	/// The blocked app this window belongs to (a dialog belongs to the app that opened it), or null.
	public static string? Of(IntPtr hwnd)
	{
		if (!Any || hwnd == IntPtr.Zero) return null;
		var owner = GetAncestor(hwnd, RootOwner);
		return Name(IdsOf(hwnd)) ?? (owner != IntPtr.Zero && owner != hwnd ? Name(IdsOf(owner)) : null);
	}

	public static void Refuse(IntPtr hwnd) { if (Of(hwnd) is { } name) throw Why(name); }

	/// Keys go to whatever is in front, and a focused control is read from there, so this is asked right before each of those.
	public static void RefuseFront() => Refuse(Native.GetForegroundWindow());

	[DllImport("user32.dll")] static extern IntPtr GetDesktopWindow();

	/// One app's own window. The desktop contains every window, so its controls would include a blocked app's.
	static void RefuseWindow(IntPtr hwnd)
	{
		if (hwnd != IntPtr.Zero && (hwnd == GetDesktopWindow() || GetAncestor(hwnd, 2 /* root */) != hwnd)) throw new UserFacing("That isn't one app's window, so while you have apps blocked I leave it alone.");
		Refuse(hwnd);
	}

	/// Blocked apps' windows that a picture would show: all of the screen, or the part in front of one window.
	static string? InPicture(IntPtr over)
	{
		string? found = null;
		Vision.RECT area = over == IntPtr.Zero ? default : Vision.Bounds(over);
		Native.EnumWindows((hwnd, _) =>
		{
			if (hwnd == over) return false; // front first: the rest is behind it
			if (!Native.IsWindowVisible(hwnd) || Native.IsIconic(hwnd) || Windows.Cloaked(hwnd)) return true;
			if (Native.ClassOf(hwnd) is "Progman" or "WorkerW" or "Shell_TrayWnd" or "Shell_SecondaryTrayWnd") return true; // the desktop and taskbar, not Explorer's folders
			var r = Vision.Bounds(hwnd);
			if (r.Right - r.Left < 8 || r.Bottom - r.Top < 8) return true;
			if (over != IntPtr.Zero && (r.Left >= area.Right || r.Right <= area.Left || r.Top >= area.Bottom || r.Bottom <= area.Top)) return true;
			found = Of(hwnd);
			return found == null;
		}, IntPtr.Zero);
		return found;
	}

	/// Asked by the shell before it takes a picture itself. hwnd 0 is the whole screen.
	public static JsonNode Picture(long hwnd)
	{
		if (hwnd != 0) Refuse(new IntPtr(hwnd));
		else if (Any && InPicture(IntPtr.Zero) is { } name) throw new UserFacing($"{name} is blocked in Settings, Permissions, and it's open on your screen. Minimise it and ask me again.");
		return new JsonObject { ["clear"] = true };
	}

	// ---------------------------------------------------------------- every request

	/// Refuses a request that would act in, look at or bring up a blocked app. Runs before the command does anything.
	public static void Check(string cmd, JsonObject a)
	{
		if (!Any) return;
		IntPtr Target() => a.Long("hwnd") != 0 ? new IntPtr(a.Long("hwnd")) : Native.GetForegroundWindow();
		switch (cmd)
		{
			case "windows.focus" or "windows.close" or "windows.state":
				RefuseWindow(new IntPtr(a.Long("hwnd")));
				break;
			case "text.type" or "text.selection" or "keys.press" or "keys.chord" or "ui.snapshot":
				RefuseWindow(Target());
				break;
			case "ocr.read" or "screen.grab":
				RefuseWindow(Target());
				if (InPicture(Target()) is { } name) throw new UserFacing($"{name} is in front of part of that window, and it's blocked in Settings, Permissions. Move it away and ask me again.");
				break;
			case "ui.act" or "accounts.fill":
				RefuseWindow(Embedded.Owns(a.Str("ref")) ? Embedded.WindowOf(a.Str("ref")) : Interface.WindowOf(a.Str("ref")));
				break;
			case "uia.find":
				foreach (var window in Windows.TopLevel().Where(w => w.process.Equals(a.Str("process"), StringComparison.OrdinalIgnoreCase))) Refuse(window.hwnd);
				break;
			case "mouse" when a.Str("action") != "where":
				Refuse(Pointer.Under(a, "x", "y"));
				if (a.Str("action") == "drag") Refuse(Pointer.Under(a, "to_x", "to_y"));
				break;
			case "apps.launch":
				RefuseEntry(a.Str("app_id"));
				break;
			case "open.uri":
				RefuseHandler(a.Str("uri").Split(':')[0], protocol: true);
				break;
			case "open.path":
				RefuseOpening(a.Str("path"));
				break;
			case "open.known_folder":
				RefuseProgram("explorer");
				break;
		}
	}

	static void RefuseOpening(string path)
	{
		var full = Path.GetFullPath(path); // the same path Opener opens: "letter.docx." and "letter.docx" are one file
		if (Directory.Exists(full)) RefuseProgram("explorer");
		else RefuseHandler(Path.GetExtension(full), protocol: false);
	}

	/// A Start menu entry by everything it could bring up: itself, its program, the browser a web app runs in, or what opens it.
	static void RefuseEntry(string appId)
	{
		if (!Known().TryGetValue(appId, out var app) && !Known(refresh: true).TryGetValue(appId, out app)) throw new UserFacing("That app isn't in the Start menu catalogue.");
		var host = Path.GetFileNameWithoutExtension(app.target);
		if (host.EndsWith("_proxy", StringComparison.OrdinalIgnoreCase)) host = host[..^6]; // chrome_proxy starts chrome
		if (Name("app:" + appId, app.id, "exe:" + host) is { } name) throw Why(name);
		if (app.id.Length > 0) return;
		var opens = app.target.Length > 0 ? app.target : appId; // a link, a document or a console snap-in
		if (Regex.Match(opens, @"^([a-z][a-z0-9+.-]+):", RegexOptions.IgnoreCase) is { Success: true } link) RefuseHandler(link.Groups[1].Value, protocol: true);
		else RefuseOpening(opens);
	}

	public static void RefuseProgram(string exe) { if (Name("exe:" + Path.GetFileNameWithoutExtension(exe)) is { } name) throw Why(name); }

	[DllImport("shlwapi.dll", CharSet = CharSet.Unicode)] static extern int AssocQueryString(uint flags, int what, string assoc, string? extra, StringBuilder? value, ref uint length);

	/// The program Windows would use for a kind of link or file.
	static void RefuseHandler(string assoc, bool protocol)
	{
		string Ask(int what)
		{
			uint length = 1024;
			var value = new StringBuilder((int)length);
			return AssocQueryString(protocol ? 0x1000u : 0u, what, assoc, null, value, ref length) == 0 ? value.ToString() : "";
		}
		string exe = assoc.Length == 0 ? "" : Ask(2 /* executable */), app = assoc.Length == 0 ? "" : Ask(21 /* AppUserModelID */);
		if (Name("exe:" + Path.GetFileNameWithoutExtension(exe), "app:" + app) is { } name) throw Why(name);
		if (Path.GetFileName(exe).Equals("OpenWith.exe", StringComparison.OrdinalIgnoreCase)) exe = ""; // Windows would ask which app: not an answer
		if (exe.Length == 0 && app.Length == 0) throw new UserFacing("I can't tell which app would open that, and you have apps blocked, so I didn't open it.");
	}

	// ---------------------------------------------------------------- music and video

	/// A media session names its app by AppUserModelID, which for an ordinary program is its file name or its own choice.
	public static bool Session(string source) =>
		Any && Name("app:" + source, "exe:" + Regex.Replace(source, @"\.exe$", "", RegexOptions.IgnoreCase), IdOf(source)) != null;

	// ---------------------------------------------------------------- which apps there are

	static readonly object Gate = new();
	static Dictionary<string, (string id, string name, string target)>? known; // AppUserModelID -> the app
	static DateTime knownAt;

	static Dictionary<string, (string id, string name, string target)> Known(bool refresh = false)
	{
		lock (Gate)
		{
			if (!refresh && known != null && DateTime.UtcNow - knownAt < TimeSpan.FromMinutes(10)) return known;
			known = Sta.Run(() =>
			{
				var list = new Dictionary<string, (string, string, string)>(StringComparer.OrdinalIgnoreCase);
				dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("Shell.Application") ?? throw new UserFacing("Shell is unavailable"))!;
				foreach (dynamic item in shell.NameSpace("shell:::{4234d49b-0245-4df3-b780-3893943456e1}").Items())
				{
					string appId = item.Path, name = item.Name;
					if (string.IsNullOrWhiteSpace(appId) || string.IsNullOrWhiteSpace(name)) continue;
					string target = item.ExtendedProperty("System.Link.TargetParsingPath") as string ?? "", arguments = item.ExtendedProperty("System.Link.Arguments") as string ?? "";
					list[appId] = (Identify(appId, target, arguments), name, target);
				}
				return list;
			});
			knownAt = DateTime.UtcNow;
			return known;
		}
	}

	/// "" for something that isn't a program (a web link, a document, a console snap-in).
	public static string Identify(string appId, string target, string arguments)
	{
		if (appId.Contains('!')) return "app:" + appId;
		if (appId.Equals("Microsoft.Windows.Explorer", StringComparison.OrdinalIgnoreCase)) return "exe:explorer";
		var exe = target.Length > 0 ? target : appId;
		if (!exe.EndsWith(".exe", StringComparison.OrdinalIgnoreCase)) return target.Length > 0 || appId.Contains("://") || appId.Contains('\\') ? "" : "app:" + appId;
		var program = Path.GetFileNameWithoutExtension(exe);
		// Installed by Squirrel (Discord, Slack): the shortcut starts an updater, which starts the program.
		var started = Regex.Match(arguments, @"--processStart[= ]+""?([^""\s]+)\.exe", RegexOptions.IgnoreCase);
		if (started.Success) return "exe:" + started.Groups[1].Value.ToLowerInvariant();
		if (program.EndsWith("_proxy", StringComparison.OrdinalIgnoreCase) || arguments.Contains("--app-id=")) return "app:" + appId; // a web app running inside a browser
		if (program.Equals("private_browsing", StringComparison.OrdinalIgnoreCase)) return "exe:firefox"; // Firefox's private window starts through this
		return "exe:" + program.ToLowerInvariant();
	}

	static string IdOf(string appId)
	{
		if (Known().TryGetValue(appId, out var app)) return app.id;
		return Known(refresh: DateTime.UtcNow - knownAt > TimeSpan.FromSeconds(20)).TryGetValue(appId, out app) ? app.id : Identify(appId, "", "");
	}

	/// For the Settings picker: installed apps, and open ones that aren't in the Start menu, each once.
	public static JsonNode Programs(List<int> excludePids)
	{
		var apps = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
		var shared = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
		foreach (var (id, name, _) in Known(refresh: true).Values.Where(app => app.id.Length > 0))
			if (!apps.TryAdd(id, name) && !name.StartsWith(apps[id], StringComparison.OrdinalIgnoreCase)) shared.Add(id);
		foreach (var id in shared.Where(id => id.StartsWith("exe:"))) apps[id] = $"{apps[id]} ({id[4..]}.exe)"; // several entries run this one program: say which
		apps["exe:explorer"] = "File Explorer";
		foreach (var window in Windows.TopLevel(excludePids: excludePids).Where(w => w.process.Length > 0 && !w.process.Equals("ApplicationFrameHost", StringComparison.OrdinalIgnoreCase)))
			if (!apps.ContainsKey("app:" + WindowAppId(window.hwnd)) && !apps.ContainsKey("app:" + Windows.StoreAppId(window.pid))) apps.TryAdd("exe:" + window.process.ToLowerInvariant(), window.process);
		return new JsonObject { ["apps"] = new JsonArray([.. apps.OrderBy(app => app.Value, StringComparer.OrdinalIgnoreCase).Select(app => (JsonNode)new JsonObject { ["id"] = app.Key, ["name"] = app.Value })]) };
	}

	// ---------------------------------------------------------------- a window's AppUserModelID

	[StructLayout(LayoutKind.Sequential, Pack = 4)] struct PropertyKey { public Guid Format; public uint Id; }
	[StructLayout(LayoutKind.Sequential)] struct PropVariant { public ushort Type; public ushort R1, R2, R3; public IntPtr Value, Value2; }
	[ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
	interface IPropertyStore
	{
		[PreserveSig] int GetCount(out uint count);
		[PreserveSig] int GetAt(uint index, out PropertyKey key);
		[PreserveSig] int GetValue(ref PropertyKey key, out PropVariant value);
	}
	[DllImport("shell32.dll")] static extern int SHGetPropertyStoreForWindow(IntPtr hwnd, ref Guid iid, [MarshalAs(UnmanagedType.Interface)] out IPropertyStore? store);
	[DllImport("ole32.dll")] static extern int PropVariantClear(ref PropVariant value);

	static string WindowAppId(IntPtr hwnd)
	{
		var iid = typeof(IPropertyStore).GUID;
		if (SHGetPropertyStoreForWindow(hwnd, ref iid, out var store) != 0 || store == null) return "";
		var key = new PropertyKey { Format = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), Id = 5 }; // System.AppUserModel.ID
		if (store.GetValue(ref key, out var value) != 0) return "";
		try { return value.Type == 31 /* VT_LPWSTR */ ? Marshal.PtrToStringUni(value.Value) ?? "" : ""; }
		finally { PropVariantClear(ref value); Marshal.ReleaseComObject(store); }
	}
}
