// yuna-winhost: Yuna's native Windows execution layer.
//
// Spawned only by the Electron main process. Protocol: one JSON object per line on stdin
//   {"id":"r1","cmd":"volume.set","args":{"level":30}}
// answered on stdout with {"id":"r1","ok":true,"result":{...}} or {"id":"r1","ok":false,"error":"..."}.
//
// Every command is a typed operation. There is no shell passthrough, no arbitrary process launch (apps come from the
// Start-menu catalogue; files must exist under the user's own folders and may not be executables), no network.
// It runs with the user's own rights (asInvoker) and never elevates.
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using System.Windows.Automation;
using Windows.Media.Control;

namespace Yuna.WinHost;

static class Program
{
	static readonly object WriteLock = new();
	static StreamWriter Out = null!;
	public const string Version = "2.3.0"; // the shell refuses to run with an older helper than it was written for (winhost.ts)

	static async Task Main()
	{
		Out = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush = true };
		var input = new StreamReader(Console.OpenStandardInput(), new UTF8Encoding(false));
		AppDomain.CurrentDomain.UnhandledException += (_, e) => Console.Error.WriteLine($"fatal: {e.ExceptionObject.GetType().Name} {(e.ExceptionObject as Exception)?.StackTrace?.Split('\n').FirstOrDefault()?.Trim()}");
		Blocked.SetFromEnvironment();
		Emit(new JsonObject { ["event"] = "ready", ["version"] = Version, ["pid"] = Environment.ProcessId });
		Watcher.Start(Emit);
		string? line;
		while ((line = await input.ReadLineAsync()) != null)
		{
			if (line.Length == 0 || line.Length > 400_000) continue;
			var captured = line;
			_ = Task.Run(() => Handle(captured));
		}
	}

	static void Emit(JsonObject message)
	{
		var text = message.ToJsonString();
		lock (WriteLock) Out.WriteLine(text);
	}

	static async Task Handle(string line)
	{
		string id = "";
		try
		{
			var request = JsonNode.Parse(line)!.AsObject();
			id = request["id"]?.GetValue<string>() ?? "";
			var cmd = request["cmd"]?.GetValue<string>() ?? "";
			var args = request["args"] as JsonObject ?? new JsonObject();
			Blocked.Set(request["blocked_apps"]);
			await Task.Run(() => Blocked.Check(cmd, args));
			var result = await Dispatch(cmd, args);
			Emit(new JsonObject { ["id"] = id, ["ok"] = true, ["result"] = result });
		}
		catch (Exception error)
		{
			var message = error is UserFacing ? error.Message : $"{error.GetType().Name}: {error.Message}";
			Emit(new JsonObject { ["id"] = id, ["ok"] = false, ["error"] = message.Length > 300 ? message[..300] : message });
		}
	}

	static Task<JsonNode?> Dispatch(string cmd, JsonObject a) => cmd switch
	{
		"hello" => Task.FromResult<JsonNode?>(new JsonObject { ["version"] = Version }),
		"apps.list" => Run(() => Apps.List(a.Bool("refresh"))),
		"apps.programs" => Run(() => Blocked.Programs(a.IntList("exclude_pids"))), // the shell only, for Settings
		"blocked.picture" => Run(() => Blocked.Picture(a.Long("hwnd"))), // the shell only, before its own screen captures
		"apps.launch" => Apps.Launch(a.Str("app_id"), a.Str("name")),
		"windows.list" => Run(() => Windows.List(a.IntList("exclude_pids"))),
		"windows.focus" => Run(() => Windows.Focus(a.Long("hwnd"))),
		"windows.close" => Closer.Close(a.Long("hwnd")),
		"windows.previous" => Run(() => Windows.Previous(a.IntList("exclude_pids"))),
		"foreground" => Windows.ForegroundInfo(a.Bool("focused_element")),
		"volume.get" => Run(() => Volume.Get()),
		"volume.set" => Run(() => Volume.Set(a.Num("level"))),
		"volume.step" => Run(() => Volume.Step(a.Num("delta"))),
		"volume.mute" => Run(() => Volume.Mute(a.Bool("mute"))),
		"media.status" => Media.Status(),
		"media.control" => Media.Control(a.Str("action"), a.Str("app")),
		"open.uri" => Opener.Uri(a.Str("uri")),
		"open.path" => Opener.Path(a.Str("path")),
		"open.known_folder" => Opener.KnownFolder(a.Str("folder")),
		"browsers.info" => Run(() => Browsers.Info()),
		"browsers.open" => Browsers.Open(a.Str("url"), a.Str("which"), a.Bool("background")),
		"ui.snapshot" => Interface.Snapshot(a),
		"ui.act" => Interface.Act(a),
		"mouse" => Run(() => Pointer.Act(a)),
		"screen.grab" => Run(() => Vision.Grab(a)),
		"keys.chord" => Run(() => Keys.Chord(a.Str("name"), a.Long("hwnd"))),
		"accounts.list" => Run(() => Credentials.List(a.Str("site"))),
		"accounts.save" => Run(() => Credentials.Save(a.Str("site"), a.Str("account"))),
		"accounts.forget" => Run(() => Credentials.Forget(a.Str("site"), a.Str("account"))),
		"accounts.fill" => Run(() => Credentials.Fill(a.Str("ref"), a.Str("site"), a.Str("account"))),
		"files.find" => Run(() => Files.Find(a.Str("query"), a.StrList("extensions"), (int)a.Num("limit", 8), a.Bool("folders"))),
		"text.type" => Run(() => Typist.Type(a.Str("text"), a.Long("hwnd"))),
		"text.selection" => Typist.Selection(a.Long("hwnd")),
		"keys.held" => Keys.Held(a.IntList("vks"), (int)a.Num("ms", 250)),
		"keys.wait_release" => Keys.WaitRelease(a.IntList("vks"), (int)a.Num("timeout_ms", 60000)),
		"uia.find" => Ui.Find(a),
		"ocr.read" => Ocr.Read(a.Long("hwnd")),
		"keys.press" => Run(() => Keys.Press(a.Str("key"), a.Long("hwnd"))),
		"files.info" => Run(() => FileOps.Info(a.Str("path"))),
		"files.move" => Run(() => FileOps.Move(a.Str("path"), a.Str("to_folder"))),
		"files.create_folder" => Run(() => FileOps.CreateFolder(a.Str("in_folder"), a.Str("name"))),
		"files.recycle" => Run(() => FileOps.Recycle(a.Str("path"), a.Bool("recursive"))),
		"clipboard.read" => Run(() => Typist.Clipboard.Peek()),
		"magnifier" => Magnifier.Set(a),
		"windows.state" => Run(() => WindowState.Set(a.Long("hwnd"), a.Str("state"))),
		_ => throw new UserFacing($"unknown command {cmd}"),
	};

	static Task<JsonNode?> Run(Func<JsonNode?> work) => Task.Run(work);
}

sealed class UserFacing(string message) : Exception(message);

public record Entry(string Name, string AppId);

static class Args
{
	public static string Str(this JsonObject a, string key) => a[key]?.GetValueKind() == JsonValueKind.String ? a[key]!.GetValue<string>() : "";
	public static bool Bool(this JsonObject a, string key) => a[key]?.GetValueKind() == JsonValueKind.True;
	public static double Num(this JsonObject a, string key, double fallback = 0) => a[key]?.GetValueKind() == JsonValueKind.Number ? double.Parse(a[key]!.ToJsonString(), System.Globalization.CultureInfo.InvariantCulture) : fallback; // whatever number type it was made as
	public static long Long(this JsonObject a, string key) => (long)a.Num(key);
	public static List<int> IntList(this JsonObject a, string key) => (a[key] as JsonArray)?.Where(n => n?.GetValueKind() == JsonValueKind.Number).Select(n => n!.GetValue<int>()).ToList() ?? [];
	public static List<string> StrList(this JsonObject a, string key) => (a[key] as JsonArray)?.Where(n => n?.GetValueKind() == JsonValueKind.String).Select(n => n!.GetValue<string>()).ToList() ?? [];
}

// ------------------------------------------------------------------------------------------------ Win32

static class Native
{
	public delegate bool EnumWindowsProc(IntPtr hwnd, IntPtr lParam);
	[DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc proc, IntPtr lParam);
	[DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hwnd);
	[DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hwnd);
	[DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr hwnd);
	[DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr hwnd, StringBuilder text, int max);
	[DllImport("user32.dll")] public static extern int GetWindowTextLength(IntPtr hwnd);
	[DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
	[DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr hwnd, uint cmd);
	[DllImport("user32.dll")] public static extern long GetWindowLongPtr(IntPtr hwnd, int index);
	[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
	[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hwnd);
	[DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hwnd);
	[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hwnd, int cmd);
	[DllImport("user32.dll")] public static extern bool IsWindow(IntPtr hwnd);
	[DllImport("user32.dll")] public static extern bool AttachThreadInput(uint from, uint to, bool attach);
	[DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
	[DllImport("user32.dll")] public static extern short GetAsyncKeyState(int vk);
	[DllImport("user32.dll", SetLastError = true)] public static extern uint SendInput(uint count, INPUT[] inputs, int size);
	[DllImport("dwmapi.dll")] public static extern int DwmGetWindowAttribute(IntPtr hwnd, int attribute, out int value, int size);
	[DllImport("user32.dll")] public static extern bool OpenClipboard(IntPtr owner);
	[DllImport("user32.dll")] public static extern bool CloseClipboard();
	[DllImport("user32.dll")] public static extern bool EmptyClipboard();
	[DllImport("user32.dll")] public static extern IntPtr GetClipboardData(uint format);
	[DllImport("user32.dll")] public static extern IntPtr SetClipboardData(uint format, IntPtr data);
	[DllImport("user32.dll")] public static extern bool IsClipboardFormatAvailable(uint format);
	[DllImport("user32.dll")] public static extern uint GetClipboardSequenceNumber();
	[DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern uint RegisterClipboardFormat(string name);
	[DllImport("kernel32.dll")] public static extern IntPtr GlobalAlloc(uint flags, UIntPtr bytes);
	[DllImport("kernel32.dll")] public static extern IntPtr GlobalLock(IntPtr handle);
	[DllImport("kernel32.dll")] public static extern bool GlobalUnlock(IntPtr handle);
	[DllImport("shell32.dll", CharSet = CharSet.Unicode)] public static extern int SHGetKnownFolderPath(ref Guid id, uint flags, IntPtr token, out IntPtr path);

	public const int GWL_EXSTYLE = -20;
	public const long WS_EX_TOOLWINDOW = 0x80, WS_EX_NOACTIVATE = 0x08000000;
	public const uint GW_OWNER = 4;
	public const int DWMWA_CLOAKED = 14;
	public const int SW_RESTORE = 9;

	public const uint INPUT_KEYBOARD = 1;
	public const uint KEYEVENTF_KEYUP = 0x2, KEYEVENTF_UNICODE = 0x4, KEYEVENTF_EXTENDEDKEY = 0x1;

	[StructLayout(LayoutKind.Sequential)]
	public struct INPUT { public uint type; public InputUnion u; }
	[StructLayout(LayoutKind.Explicit)]
	public struct InputUnion { [FieldOffset(0)] public MOUSEINPUT mi; [FieldOffset(0)] public KEYBDINPUT ki; }
	[StructLayout(LayoutKind.Sequential)]
	public struct MOUSEINPUT { public int dx, dy; public uint mouseData, dwFlags, time; public IntPtr dwExtraInfo; }
	[StructLayout(LayoutKind.Sequential)]
	public struct KEYBDINPUT { public ushort wVk, wScan; public uint dwFlags, time; public IntPtr dwExtraInfo; }

	public static INPUT Key(ushort vk, bool up, bool extended = false) => new()
	{
		type = INPUT_KEYBOARD,
		u = new InputUnion { ki = new KEYBDINPUT { wVk = vk, dwFlags = (up ? KEYEVENTF_KEYUP : 0) | (extended ? KEYEVENTF_EXTENDEDKEY : 0) } },
	};
	public static INPUT Unicode(char c, bool up) => new()
	{
		type = INPUT_KEYBOARD,
		u = new InputUnion { ki = new KEYBDINPUT { wScan = c, dwFlags = KEYEVENTF_UNICODE | (up ? KEYEVENTF_KEYUP : 0) } },
	};
	public static void Send(List<INPUT> inputs)
	{
		if (inputs.Count == 0) return;
		var sent = SendInput((uint)inputs.Count, inputs.ToArray(), Marshal.SizeOf<INPUT>());
		if (sent != inputs.Count) throw new UserFacing("Windows blocked the keystrokes (is an admin window in front?)");
	}

	[DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr hwnd, StringBuilder name, int max);
	public static string ClassOf(IntPtr hwnd)
	{
		var name = new StringBuilder(128);
		GetClassName(hwnd, name, name.Capacity);
		return name.ToString();
	}

	public static string Title(IntPtr hwnd)
	{
		var length = GetWindowTextLength(hwnd);
		if (length <= 0) return "";
		var text = new StringBuilder(length + 1);
		GetWindowText(hwnd, text, text.Capacity);
		return text.ToString();
	}

	public static (int pid, string process) Owner(IntPtr hwnd)
	{
		GetWindowThreadProcessId(hwnd, out var pid);
		try { using var p = Process.GetProcessById((int)pid); return ((int)pid, p.ProcessName); }
		catch { return ((int)pid, ""); }
	}
}

// ------------------------------------------------------------------------------------------------ apps

static class Apps
{
	static readonly Regex Risky = new(@"\b(uninstall|remove|restore|reset|backup|delete|repair|format|wipe|recovery|factory)\b", RegexOptions.IgnoreCase | RegexOptions.Compiled);
	static List<Entry>? cache;
	static DateTime cachedAt;

	static List<Entry> Catalogue(bool refresh)
	{
		if (!refresh && cache != null && DateTime.UtcNow - cachedAt < TimeSpan.FromMinutes(10)) return cache;
		// The Start menu's own catalogue (shell:AppsFolder): installed desktop and Store apps, as the user sees them.
		var result = Sta.Run(() =>
		{
			var list = new List<Entry>();
			var type = Type.GetTypeFromProgID("Shell.Application") ?? throw new UserFacing("Shell is unavailable");
			dynamic shell = Activator.CreateInstance(type)!;
			dynamic folder = shell.NameSpace("shell:::{4234d49b-0245-4df3-b780-3893943456e1}");
			foreach (dynamic item in folder.Items())
			{
				string name = item.Name;
				string path = item.Path;
				if (!string.IsNullOrWhiteSpace(name) && !string.IsNullOrWhiteSpace(path)) list.Add(new Entry(name, path));
			}
			return list;
		});
		cache = result;
		cachedAt = DateTime.UtcNow;
		return result;
	}

	public static JsonNode List(bool refresh)
	{
		var array = new JsonArray();
		foreach (var e in Catalogue(refresh)) array.Add(new JsonObject { ["name"] = e.Name, ["app_id"] = e.AppId });
		return new JsonObject { ["apps"] = array };
	}

	public static async Task<JsonNode?> Launch(string appId, string name)
	{
		var entry = Catalogue(false).FirstOrDefault(e => e.AppId == appId) ?? Catalogue(true).FirstOrDefault(e => e.AppId == appId)
			?? throw new UserFacing("That app isn't in the Start menu catalogue.");
		// The catalogue also lists maintenance scripts and uninstallers. Yuna opens apps, never those.
		var extension = System.IO.Path.GetExtension(entry.AppId).ToLowerInvariant();
		if (extension is ".bat" or ".cmd" or ".ps1" or ".vbs" or ".js" or ".wsf" or ".msi" or ".reg" || Risky.IsMatch(entry.Name))
			throw new UserFacing($"“{entry.Name}” looks like a maintenance or uninstall entry, so I won't start it. Open it yourself if you need it.");
		// Already open? Bring it forward instead of starting a second copy.
		var existing = Windows.FindAppWindow(entry);
		if (existing != IntPtr.Zero)
		{
			Blocked.Refuse(existing);
			var focused = Windows.ForceForeground(existing);
			return new JsonObject { ["already_running"] = true, ["focused"] = focused, ["window"] = Windows.Describe(existing) };
		}
		var before = Windows.TopLevel(includeAll: true).Select(w => w.hwnd).ToHashSet();
		Process.Start(new ProcessStartInfo("explorer.exe", $"shell:AppsFolder\\{entry.AppId}") { UseShellExecute = false });
		// Verify from the desktop itself: a new window that belongs to this app.
		var deadline = DateTime.UtcNow.AddSeconds(12);
		while (DateTime.UtcNow < deadline)
		{
			await Task.Delay(250);
			var match = Windows.FindAppWindow(entry, exclude: before);
			if (match != IntPtr.Zero)
			{
				await Task.Delay(150);
				if (!Native.IsWindow(match)) continue; // a splash screen: wait for the real window
				var inFront = Windows.ForceForeground(match);
				return new JsonObject { ["launched"] = true, ["window"] = Windows.Describe(match), ["foreground"] = inFront };
			}
		}
		return new JsonObject { ["launched"] = false, ["detail"] = "Started it, but no window appeared within 12 s." };
	}

	public static string ExeName(string appId)
	{
		if (appId.EndsWith(".exe", StringComparison.OrdinalIgnoreCase)) return System.IO.Path.GetFileNameWithoutExtension(appId);
		return "";
	}
}

static class Sta
{
	public static T Run<T>(Func<T> work)
	{
		T? result = default;
		Exception? failure = null;
		var thread = new Thread(() =>
		{
			try { result = work(); } catch (Exception e) { failure = e; }
		});
		thread.SetApartmentState(ApartmentState.STA);
		thread.Start();
		if (!thread.Join(TimeSpan.FromSeconds(10))) throw new UserFacing("Windows took too long to answer.");
		if (failure != null) throw failure;
		return result!;
	}
}

// ------------------------------------------------------------------------------------------------ windows

static class Windows
{
	public record Win(IntPtr hwnd, string title, int pid, string process);

	internal static bool Cloaked(IntPtr hwnd) => Native.DwmGetWindowAttribute(hwnd, Native.DWMWA_CLOAKED, out var value, 4) == 0 && value != 0;

	public static List<Win> TopLevel(bool includeAll = false, ICollection<int>? excludePids = null)
	{
		var list = new List<Win>();
		Native.EnumWindows((hwnd, _) =>
		{
			if (!Native.IsWindowVisible(hwnd)) return true;
			var title = Native.Title(hwnd);
			if (!includeAll)
			{
				if (string.IsNullOrWhiteSpace(title) || title == "Program Manager") return true;
				var ex = Native.GetWindowLongPtr(hwnd, Native.GWL_EXSTYLE);
				if ((ex & Native.WS_EX_TOOLWINDOW) != 0 || (ex & Native.WS_EX_NOACTIVATE) != 0) return true;
				if (Native.GetWindow(hwnd, Native.GW_OWNER) != IntPtr.Zero) return true;
				if (Cloaked(hwnd)) return true;
			}
			var (pid, process) = Native.Owner(hwnd);
			if (excludePids != null && excludePids.Contains(pid)) return true;
			list.Add(new Win(hwnd, title, pid, process));
			return true;
		}, IntPtr.Zero);
		return list; // z-order, front first
	}

	public static JsonObject Describe(IntPtr hwnd)
	{
		var (pid, process) = Native.Owner(hwnd);
		return new JsonObject { ["hwnd"] = hwnd.ToInt64(), ["title"] = Blocked.Of(hwnd) ?? Native.Title(hwnd), ["process"] = process, ["pid"] = pid, ["runs_commands"] = Launcher.Is(hwnd) ? true : null };
	}

	public static JsonNode List(List<int> excludePids)
	{
		var array = new JsonArray();
		foreach (var w in TopLevel(excludePids: excludePids))
			array.Add(new JsonObject { ["hwnd"] = w.hwnd.ToInt64(), ["title"] = Blocked.Of(w.hwnd) ?? w.title /* a blocked app is named, never what it shows */, ["process"] = w.process, ["pid"] = w.pid, ["minimized"] = Native.IsIconic(w.hwnd) });
		return new JsonObject { ["windows"] = array, ["foreground"] = Native.GetForegroundWindow().ToInt64() };
	}

	static readonly Regex Word = new("[a-z0-9]+", RegexOptions.Compiled);
	static readonly HashSet<string> Vague = ["desktop", "windows", "microsoft", "google", "app", "the", "for", "studio", "visual", "new", "pro"];

	[DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern int GetApplicationUserModelId(IntPtr process, ref uint length, StringBuilder id);

	internal static string StoreAppId(int pid)
	{
		try
		{
			using var process = Process.GetProcessById(pid);
			uint length = 512;
			var id = new StringBuilder((int)length);
			return GetApplicationUserModelId(process.Handle, ref length, id) == 0 ? id.ToString() : "";
		}
		catch (Exception) { return ""; } // another user's or a protected process
	}

	/// The window of a catalogue app: by its Store identity, then its program name, then its name in the window frame
	/// Windows gives Store apps. A web page or document that merely mentions the app in its title is not the app.
	public static IntPtr FindAppWindow(Entry entry, HashSet<IntPtr>? exclude = null)
	{
		var exe = Apps.ExeName(entry.AppId);
		var name = entry.Name.ToLowerInvariant();
		var words = Word.Matches(name).Select(m => m.Value).Where(w => w.Length > 2 && !Vague.Contains(w)).ToList();
		var open = TopLevel().Where(w => exclude == null || !exclude.Contains(w.hwnd)).ToList();
		if (exe.Length > 0) return open.FirstOrDefault(w => w.process.Equals(exe, StringComparison.OrdinalIgnoreCase))?.hwnd ?? IntPtr.Zero;
		var match = (entry.AppId.Contains('!') ? open.FirstOrDefault(w => StoreAppId(w.pid).Equals(entry.AppId, StringComparison.OrdinalIgnoreCase)) : null)
			?? open.FirstOrDefault(w => w.process.Equals(name.Replace(" ", ""), StringComparison.OrdinalIgnoreCase))
			?? open.FirstOrDefault(w => words.Any(word => word.Length > 3 && w.process.Contains(word, StringComparison.OrdinalIgnoreCase)))
			?? open.FirstOrDefault(w => w.process.Equals("ApplicationFrameHost", StringComparison.OrdinalIgnoreCase) && w.title.Contains(name, StringComparison.OrdinalIgnoreCase));
		return match?.hwnd ?? IntPtr.Zero;
	}

	[DllImport("user32.dll")] static extern bool IsHungAppWindow(IntPtr hwnd);

	static bool InFront(IntPtr hwnd, int ms)
	{
		for (var waited = 0; waited < ms; waited += 15)
		{
			if (Native.GetForegroundWindow() == hwnd) return true;
			Thread.Sleep(15);
		}
		return Native.GetForegroundWindow() == hwnd;
	}

	static void Ask(IntPtr hwnd)
	{
		var front = Native.GetForegroundWindow();
		var theirs = Native.GetWindowThreadProcessId(front, out _);
		var ours = Native.GetCurrentThreadId();
		var attached = theirs != 0 && theirs != ours && !IsHungAppWindow(front) && Native.AttachThreadInput(ours, theirs, true);
		try { Native.BringWindowToTop(hwnd); Native.SetForegroundWindow(hwnd); }
		finally { if (attached) Native.AttachThreadInput(ours, theirs, false); }
	}

	/// Brings a window to the front and says whether it really is there. Windows refuses this to a program that didn't get
	/// the last input, so if asking fails, a neutral key (one no app reacts to) makes this process the last to have sent
	/// input, and as a last resort the window is minimised and restored, which always activates it.
	/// `owners`: giving the owner back the window they were in, which may be of an app Yuna is kept out of.
	public static bool ForceForeground(IntPtr hwnd, bool owners = false)
	{
		if (!owners) Blocked.Refuse(hwnd);
		if (!Native.IsWindow(hwnd)) throw new UserFacing("That window is gone.");
		if (Native.IsIconic(hwnd)) Native.ShowWindow(hwnd, Native.SW_RESTORE);
		if (Native.GetForegroundWindow() == hwnd) return true;
		Ask(hwnd);
		if (InFront(hwnd, 200)) return true;
		const ushort neutral = 0xE8; // unassigned virtual key
		Native.Send([Native.Key(neutral, false), Native.Key(neutral, true)]);
		Ask(hwnd);
		if (InFront(hwnd, 250)) return true;
		var maximised = Native.IsZoomed(hwnd);
		Native.ShowWindow(hwnd, 6);
		Native.ShowWindow(hwnd, maximised ? 3 : Native.SW_RESTORE);
		Ask(hwnd);
		return InFront(hwnd, 400);
	}

	public static JsonNode Focus(long hwnd)
	{
		var handle = new IntPtr(hwnd);
		var ok = ForceForeground(handle);
		return new JsonObject { ["focused"] = ok, ["window"] = Describe(handle) };
	}

	public static JsonNode Previous(List<int> excludePids)
	{
		var windows = TopLevel(excludePids: excludePids);
		windows = [.. windows.Where((w, i) => i == 0 || Blocked.Of(w.hwnd) == null)];
		if (windows.Count < 2) throw new UserFacing("There's no other window to switch to.");
		var current = windows[0];
		var previous = windows.Skip(1).FirstOrDefault(w => w.process != current.process) ?? windows[1];
		var ok = ForceForeground(previous.hwnd);
		return new JsonObject { ["focused"] = ok, ["from"] = Describe(current.hwnd), ["window"] = Describe(previous.hwnd) };
	}

	public static async Task<JsonNode?> ForegroundInfo(bool withElement)
	{
		var hwnd = Native.GetForegroundWindow();
		var info = Describe(hwnd);
		if (withElement && Blocked.Of(hwnd) == null)
		{
			try
			{
				var element = await Task.Run(() => AutomationElement.FocusedElement).WaitAsync(TimeSpan.FromSeconds(1.5));
				if (element != null)
				{
					var current = element.Current;
					var editable = element.TryGetCurrentPattern(ValuePattern.Pattern, out var vp) && !((ValuePattern)vp).Current.IsReadOnly
						|| current.ControlType == ControlType.Document || current.ControlType == ControlType.Edit;
					var secret = Secret.Is(element, current.IsPassword);
					info["focused_element"] = new JsonObject
					{
						["control_type"] = current.ControlType.ProgrammaticName.Replace("ControlType.", ""),
						["name"] = Clip(current.Name, 80),
						["editable"] = editable,
						["password"] = secret,
						["value"] = !secret && element.TryGetCurrentPattern(ValuePattern.Pattern, out var held) ? Clip(Secret.Hide(((ValuePattern)held).Current.Value) ?? "", 200) : null,
					};
				}
			}
			catch (Exception) { info["focused_element"] = null; }
		}
		return info;
	}

	public static string Clip(string? text, int max) => string.IsNullOrEmpty(text) ? "" : text.Length > max ? text[..max] : text;
}

// ------------------------------------------------------------------------------------------------ volume (Core Audio)

[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumeratorCom { }

[ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator
{
	[PreserveSig] int EnumAudioEndpoints(int dataFlow, int stateMask, out IntPtr devices);
	[PreserveSig] int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice device);
}

[ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice
{
	[PreserveSig] int Activate(ref Guid iid, int clsCtx, IntPtr activationParams, [MarshalAs(UnmanagedType.IUnknown)] out object endpoint);
}

[ComImport, Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume
{
	[PreserveSig] int RegisterControlChangeNotify(IntPtr notify);
	[PreserveSig] int UnregisterControlChangeNotify(IntPtr notify);
	[PreserveSig] int GetChannelCount(out uint count);
	[PreserveSig] int SetMasterVolumeLevel(float levelDb, ref Guid context);
	[PreserveSig] int SetMasterVolumeLevelScalar(float level, ref Guid context);
	[PreserveSig] int GetMasterVolumeLevel(out float levelDb);
	[PreserveSig] int GetMasterVolumeLevelScalar(out float level);
	[PreserveSig] int SetChannelVolumeLevel(uint channel, float levelDb, ref Guid context);
	[PreserveSig] int SetChannelVolumeLevelScalar(uint channel, float level, ref Guid context);
	[PreserveSig] int GetChannelVolumeLevel(uint channel, out float levelDb);
	[PreserveSig] int GetChannelVolumeLevelScalar(uint channel, out float level);
	[PreserveSig] int SetMute([MarshalAs(UnmanagedType.Bool)] bool mute, ref Guid context);
	[PreserveSig] int GetMute([MarshalAs(UnmanagedType.Bool)] out bool mute);
}

static class Volume
{
	static IAudioEndpointVolume Endpoint()
	{
		var enumerator = (IMMDeviceEnumerator)new MMDeviceEnumeratorCom();
		Marshal.ThrowExceptionForHR(enumerator.GetDefaultAudioEndpoint(0 /* render */, 1 /* multimedia */, out var device));
		var iid = typeof(IAudioEndpointVolume).GUID;
		Marshal.ThrowExceptionForHR(device.Activate(ref iid, 23 /* CLSCTX_ALL */, IntPtr.Zero, out var endpoint));
		return (IAudioEndpointVolume)endpoint;
	}

	static JsonObject Read(IAudioEndpointVolume endpoint)
	{
		endpoint.GetMasterVolumeLevelScalar(out var level);
		endpoint.GetMute(out var muted);
		return new JsonObject { ["level"] = (int)Math.Round(level * 100), ["muted"] = muted };
	}

	public static JsonNode Get() => Read(Endpoint());

	public static JsonNode Set(double level)
	{
		if (double.IsNaN(level) || level < 0 || level > 100) throw new UserFacing("Volume must be between 0 and 100.");
		var endpoint = Endpoint();
		var before = Read(endpoint);
		var context = Guid.Empty;
		Marshal.ThrowExceptionForHR(endpoint.SetMasterVolumeLevelScalar((float)(level / 100.0), ref context));
		if (level > 0) endpoint.SetMute(false, ref context);
		return new JsonObject { ["before"] = before, ["after"] = Read(endpoint) };
	}

	public static JsonNode Step(double delta)
	{
		var endpoint = Endpoint();
		endpoint.GetMasterVolumeLevelScalar(out var level);
		return Set(Math.Clamp(Math.Round(level * 100 + delta), 0, 100));
	}

	public static JsonNode Mute(bool mute)
	{
		var endpoint = Endpoint();
		var before = Read(endpoint);
		var context = Guid.Empty;
		Marshal.ThrowExceptionForHR(endpoint.SetMute(mute, ref context));
		return new JsonObject { ["before"] = before, ["after"] = Read(endpoint) };
	}
}

// ------------------------------------------------------------------------------------------------ media sessions

static class Media
{
	static async Task<JsonObject> Describe(GlobalSystemMediaTransportControlsSession session)
	{
		var info = session.GetPlaybackInfo();
		var result = new JsonObject
		{
			["app"] = session.SourceAppUserModelId,
			["status"] = info?.PlaybackStatus.ToString().ToLowerInvariant() ?? "unknown",
		};
		try
		{
			var props = await session.TryGetMediaPropertiesAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(2));
			result["title"] = props?.Title ?? "";
			result["artist"] = props?.Artist ?? "";
			result["album"] = props?.AlbumTitle ?? "";
		}
		catch (Exception) { result["title"] = ""; }
		return result;
	}

	static async Task<GlobalSystemMediaTransportControlsSessionManager> Manager() =>
		await GlobalSystemMediaTransportControlsSessionManager.RequestAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(3));

	public static async Task<JsonNode?> Status()
	{
		var manager = await Manager();
		var sessions = new JsonArray();
		foreach (var session in manager.GetSessions()) if (!Blocked.Session(session.SourceAppUserModelId)) sessions.Add(await Describe(session));
		var current = manager.GetCurrentSession();
		return new JsonObject { ["current"] = current != null && !Blocked.Session(current.SourceAppUserModelId) ? await Describe(current) : null, ["sessions"] = sessions };
	}

	public static async Task<JsonNode?> Control(string action, string app)
	{
		var manager = await Manager();
		GlobalSystemMediaTransportControlsSession? session = null;
		if (!string.IsNullOrEmpty(app))
			session = manager.GetSessions().FirstOrDefault(s => s.SourceAppUserModelId.Contains(app, StringComparison.OrdinalIgnoreCase));
		session ??= manager.GetCurrentSession();
		if (session != null && Blocked.Session(session.SourceAppUserModelId)) throw new UserFacing("What's playing is in an app you blocked in Settings, Permissions, so I left it alone.");
		bool ok;
		string method;
		if (session != null)
		{
			method = "media session";
			ok = action switch
			{
				"play" => await session.TryPlayAsync(),
				"pause" => await session.TryPauseAsync(),
				"toggle" => await session.TryTogglePlayPauseAsync(),
				"next" => await session.TrySkipNextAsync(),
				"previous" => await session.TrySkipPreviousAsync(),
				"stop" => await session.TryStopAsync(),
				_ => throw new UserFacing("Unknown media action."),
			};
		}
		else
		{
			// No app has registered a media session: the media keys are the only universal control.
			method = "media key";
			ushort vk = action switch { "next" => 0xB0, "previous" => 0xB1, "stop" => 0xB2, "play" or "pause" or "toggle" => 0xB3, _ => throw new UserFacing("Unknown media action.") };
			Native.Send([Native.Key(vk, false, true), Native.Key(vk, true, true)]);
			ok = true;
		}
		await Task.Delay(action is "next" or "previous" ? 900 : 500);
		var after = (session != null ? await Describe(session) : null) ?? (manager.GetCurrentSession() is { } current ? await Describe(current) : null);
		return new JsonObject { ["accepted"] = ok, ["method"] = method, ["after"] = after };
	}
}

// ------------------------------------------------------------------------------------------------ opening things

static class Opener
{
	static readonly string[] Schemes = ["http", "https", "spotify", "mailto", "ms-settings", "vscode", "whatsapp", "discord"];
	static readonly HashSet<string> Executable = new(StringComparer.OrdinalIgnoreCase)
	{
		".exe", ".com", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".msi", ".msp", ".scr",
		".hta", ".jar", ".reg", ".lnk", ".url", ".cpl", ".msc", ".pif", ".application", ".appref-ms", ".settingcontent-ms", ".sys", ".dll",
		// Run by an interpreter when one is installed: opening the file is running it.
		".py", ".pyw", ".pyc", ".pyz", ".pyzw", ".rb", ".rbw", ".php", ".phar", ".sh", ".bash", ".zsh", ".pl", ".lua", ".tcl", ".ahk", ".au3", ".jnlp", ".mjs", ".cjs",
		".ps1xml", ".psd1", ".sct", ".ws", ".inf", ".chm", ".gadget", ".xll", ".msix", ".msixbundle", ".appx", ".appxbundle", ".appinstaller", ".iso", ".img", ".vhd", ".vhdx", ".library-ms", ".search-ms", ".theme", ".diagcab",
	};

	/// `seconds`: how long to look for the window this opened. A link that names nothing to look for (spotify:, vscode:, mailto:)
	/// usually lands in a program that is already running and shows no new window, so waiting the full time only slows the caller.
	static async Task<JsonNode?> Open(ProcessStartInfo what, string hint, JsonObject result, double seconds = 10)
	{
		foreach (var (key, value) in await Shown.After(() => Process.Start(what)?.Dispose(), hint, seconds: seconds)) result[key] = value?.DeepClone();
		return result;
	}

	public static Task<JsonNode?> Uri(string uri)
	{
		if (!System.Uri.TryCreate(uri, UriKind.Absolute, out var parsed) || !Schemes.Contains(parsed.Scheme.ToLowerInvariant()))
			throw new UserFacing("I only open web, Spotify, VS Code, mail, chat and Settings links.");
		var named = parsed.Scheme == "ms-settings";
		return Open(new ProcessStartInfo(parsed.AbsoluteUri) { UseShellExecute = true }, named ? "Settings" : "", new JsonObject { ["opened"] = parsed.Scheme + ":" }, named ? 10 : 3);
	}

	public static IEnumerable<string> UserRoots()
	{
		var home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
		var roots = new List<string>
		{
			Environment.GetFolderPath(Environment.SpecialFolder.Desktop),
			Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments),
			KnownPath(new Guid("374DE290-123F-4565-9164-39C4925E467B")) ?? System.IO.Path.Combine(home, "Downloads"),
			Environment.GetFolderPath(Environment.SpecialFolder.MyPictures),
			Environment.GetFolderPath(Environment.SpecialFolder.MyMusic),
			Environment.GetFolderPath(Environment.SpecialFolder.MyVideos),
			Environment.GetEnvironmentVariable("OneDrive") ?? "",
			home,
		};
		return roots.Where(r => !string.IsNullOrEmpty(r) && Directory.Exists(r)).Distinct(StringComparer.OrdinalIgnoreCase);
	}

	static string? KnownPath(Guid id)
	{
		if (Native.SHGetKnownFolderPath(ref id, 0, IntPtr.Zero, out var pointer) != 0) return null;
		var path = Marshal.PtrToStringUni(pointer);
		Marshal.FreeCoTaskMem(pointer);
		return path;
	}

	public static Task<JsonNode?> Path(string path)
	{
		var full = System.IO.Path.GetFullPath(path);
		var home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
		if (!full.StartsWith(home + System.IO.Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
			throw new UserFacing("I only open things inside your own user folder.");
		if (full.Split(System.IO.Path.DirectorySeparatorChar).Any(part => part.Equals("AppData", StringComparison.OrdinalIgnoreCase)))
			throw new UserFacing("I don't open app data folders.");
		var isDirectory = Directory.Exists(full);
		if (!isDirectory && !File.Exists(full)) throw new UserFacing("That file doesn't exist any more.");
		if (!isDirectory && Executable.Contains(System.IO.Path.GetExtension(full)))
			throw new UserFacing("That's a program or script, and opening it would run it. I can show it in VS Code instead.");
		var hint = isDirectory ? System.IO.Path.GetFileName(full) : System.IO.Path.GetFileNameWithoutExtension(full);
		return Open(new ProcessStartInfo(full) { UseShellExecute = true }, hint, new JsonObject { ["opened"] = full, ["kind"] = isDirectory ? "folder" : "file" });
	}

	public static Task<JsonNode?> KnownFolder(string folder)
	{
		var path = KnownFolderPath(folder) ?? throw new UserFacing("I know Desktop, Documents, Downloads, Pictures, Music, Videos and your home folder.");
		return Open(new ProcessStartInfo(path) { UseShellExecute = true }, System.IO.Path.GetFileName(path), new JsonObject { ["opened"] = path });
	}

	/// The real path of a standard folder by name, or null if the name isn't one.
	public static string? KnownFolderPath(string folder)
	{
		var home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
		return folder.ToLowerInvariant() switch
		{
			"desktop" => Environment.GetFolderPath(Environment.SpecialFolder.Desktop),
			"documents" => Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments),
			"downloads" => KnownPath(new Guid("374DE290-123F-4565-9164-39C4925E467B")) ?? System.IO.Path.Combine(home, "Downloads"),
			"pictures" => Environment.GetFolderPath(Environment.SpecialFolder.MyPictures),
			"music" => Environment.GetFolderPath(Environment.SpecialFolder.MyMusic),
			"videos" => Environment.GetFolderPath(Environment.SpecialFolder.MyVideos),
			"home" => home,
			_ => null,
		};
	}
}

// ------------------------------------------------------------------------------------------------ files

static class Files
{
	static readonly HashSet<string> SkipDirs = new(StringComparer.OrdinalIgnoreCase)
	{
		"node_modules", ".git", "AppData", "$Recycle.Bin", "__pycache__", ".venv", "venv", ".cache", ".npm", ".nuget", ".vscode",
		".idea", "site-packages", "obj", ".next", ".gradle", ".m2", "Application Data", "Local Settings",
	};

	public static JsonNode Find(string query, List<string> extensions, int limit, bool folders = false)
	{
		limit = Math.Clamp(limit, 1, 25);
		var words = Regex.Matches(query.ToLowerInvariant(), "[\\p{L}\\p{N}]+").Select(m => m.Value).ToList();
		var exts = extensions.Select(e => e.StartsWith('.') ? e.ToLowerInvariant() : "." + e.ToLowerInvariant()).ToHashSet();
		if (words.Count == 0 && exts.Count == 0) throw new UserFacing("Tell me a name or a kind of file to look for.");
		if (folders && words.Count == 0) throw new UserFacing("Tell me the folder's name.");
		var found = new List<FileSystemInfo>();
		var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
		var watch = Stopwatch.StartNew();
		var scanned = 0;
		var queue = new Queue<(string dir, int depth)>(Opener.UserRoots().Select(r => (r, 0)));
		while (queue.Count > 0 && watch.ElapsedMilliseconds < 4000 && scanned < 120_000)
		{
			var (dir, depth) = queue.Dequeue();
			if (!seen.Add(dir)) continue;
			IEnumerable<string> entries;
			try { entries = Directory.EnumerateFileSystemEntries(dir); } catch { continue; }
			foreach (var entry in entries)
			{
				scanned++;
				var name = System.IO.Path.GetFileName(entry);
				if (name.StartsWith('.') && name.Length > 1) continue;
				FileAttributes attributes;
				try { attributes = File.GetAttributes(entry); } catch { continue; }
				if ((attributes & FileAttributes.Directory) != 0)
				{
					if ((attributes & (FileAttributes.ReparsePoint | FileAttributes.System)) != 0 || SkipDirs.Contains(name)) continue;
					if (folders && words.All(name.ToLowerInvariant().Contains)) { try { found.Add(new DirectoryInfo(entry)); } catch { } }
					if (depth < 6) queue.Enqueue((entry, depth + 1));
					continue;
				}
				if (folders) continue;
				var lower = name.ToLowerInvariant();
				if (exts.Count > 0 && !exts.Contains(System.IO.Path.GetExtension(lower))) continue;
				if (words.Count > 0 && !words.All(lower.Contains)) continue;
				try { found.Add(new FileInfo(entry)); } catch { }
			}
		}
		var array = new JsonArray();
		foreach (var file in found.OrderByDescending(f => f.LastWriteTimeUtc).Take(limit))
			array.Add(new JsonObject { ["path"] = file.FullName, ["name"] = file.Name, ["modified"] = file.LastWriteTimeUtc.ToString("o"), ["kind"] = file is DirectoryInfo ? "folder" : "file", ["size"] = file is FileInfo info ? info.Length : 0 });
		return new JsonObject { ["files"] = array, ["scanned"] = scanned, ["ms"] = watch.ElapsedMilliseconds, ["complete"] = queue.Count == 0 };
	}
}

// ------------------------------------------------------------------------------------------------ typing and selection

static class Typist
{
	static readonly int[] Modifiers = [0x10, 0x11, 0x12, 0x5B, 0x5C]; // shift, ctrl, alt, left/right win

	static void WaitForModifiersUp()
	{
		// Injected characters would combine with a held Ctrl/Alt/Win into shortcuts. Never type while one is down.
		for (var i = 0; i < 150; i++)
		{
			if (!Modifiers.Any(vk => (Native.GetAsyncKeyState(vk) & 0x8000) != 0)) return;
			Thread.Sleep(20);
		}
		throw new UserFacing("A modifier key is still held down, so I didn't type anything.");
	}

	static void EnsureTarget(long hwnd)
	{
		if (hwnd == 0) return;
		var handle = new IntPtr(hwnd);
		if (Native.GetForegroundWindow() != handle && !Windows.ForceForeground(handle))
			throw new UserFacing("I couldn't get back to the window you were in, so I didn't type anything.");
	}

	// Typing must never silently replace a lot of the user's text (an app may restore a document fully selected).
	static void GuardSelection()
	{
		if (SelectedLength() > 200)
			throw new UserFacing("A lot of text is selected there, and typing would replace it. Click where the text should go, then ask me again.");
	}

	static int SelectedLength()
	{
		try
		{
			var task = Task.Run(() =>
			{
				var element = AutomationElement.FocusedElement;
				if (element != null && element.TryGetCurrentPattern(TextPattern.Pattern, out var pattern))
					return ((TextPattern)pattern).GetSelection().Sum(r => r.GetText(201).Length);
				return 0;
			});
			return task.Wait(TimeSpan.FromSeconds(2)) ? task.Result : 0;
		}
		catch (Exception) { return 0; }
	}

	public static JsonNode Type(string text, long hwnd)
	{
		if (string.IsNullOrEmpty(text)) throw new UserFacing("Nothing to type.");
		if (text.Length > 8000) throw new UserFacing("That's too long to type in one go.");
		EnsureTarget(hwnd);
		WaitForModifiersUp();
		GuardSelection();
		var target = Native.GetForegroundWindow();
		Blocked.Refuse(target); // the very window typed into: Characters and Paste stop if another comes forward
		var (known, editable, password, before) = Focused();
		if (password) throw new UserFacing("That's a password box, so I won't type there.");
		if (known && !editable) throw new UserFacing("The cursor isn't in a text box. Tell me which box to type in, or click in it first.");
		var normalised = text.Replace("\r\n", "\n").Replace('\r', '\n');
		if (normalised.Contains('\n')) Launcher.RefuseEnter(target); // a line break there runs what was typed
		// Complex scripts (Devanagari's combining signs) and long text go in as one paste: some modern text engines
		// (Windows 11 Notepad) garble fast injected Unicode keys. A paste is also a single Ctrl+Z for the user.
		if ((normalised.Any(c => c > 0x2FF) || normalised.Length > 300) && Clipboard.CanRestore())
		{
			Clipboard.Paste(normalised.Replace("\n", "\r\n"), target);
			return Typed(normalised, "paste", target, before);
		}
		Characters(normalised, target);
		return Typed(normalised, "keys", target, before);
	}

	/// Sends text as Unicode keystrokes. A new line is Shift+Enter: a line break in chat apps and editors alike, where a
	/// plain Enter could send a message.
	public static void Characters(string text, IntPtr target)
	{
		text = new string(text.Replace("\r\n", "\n").Replace('\r', '\n').Where(c => c is '\n' or '\t' || !char.IsControl(c)).ToArray()); // a lone CR is Enter too
		if (text.Contains('\n')) Launcher.RefuseEnter(target); // every path that types goes through here
		var inputs = new List<Native.INPUT>();
		foreach (var c in text)
		{
			if (c == '\n')
			{
				inputs.Add(Native.Key(0x10, false));
				inputs.Add(Native.Key(0x0D, false));
				inputs.Add(Native.Key(0x0D, true));
				inputs.Add(Native.Key(0x10, true));
			}
			else
			{
				inputs.Add(Native.Unicode(c, false));
				inputs.Add(Native.Unicode(c, true));
			}
			if (inputs.Count >= 400)
			{
				if (Native.GetForegroundWindow() != target) throw new UserFacing("The window changed while I was typing, so I stopped.");
				Blocked.Refuse(target);
				Native.Send(inputs);
				inputs.Clear();
				Thread.Sleep(5);
			}
		}
		if (Native.GetForegroundWindow() != target) throw new UserFacing("The window changed while I was typing, so I stopped.");
		Blocked.Refuse(target);
		Native.Send(inputs);
	}

	/// What the focused control is, and the text it holds. Null text: the app doesn't let anyone read it.
	static (bool known, bool editable, bool password, string? text) Focused()
	{
		try
		{
			var task = Task.Run<(bool, bool, bool, string?)>(() =>
			{
				var e = AutomationElement.FocusedElement;
				if (e == null) return (false, false, false, null);
				var type = e.Current.ControlType;
				var value = e.TryGetCurrentPattern(ValuePattern.Pattern, out var v) ? (ValuePattern)v : null;
				var text = e.TryGetCurrentPattern(TextPattern.Pattern, out var t) ? (TextPattern)t : null;
				if (Secret.Is(e, e.Current.IsPassword)) return (true, true, true, null);
				// Plainly not for typing. Anything else might be an editor Windows doesn't recognise, so it gets the benefit.
				var refuses = value == null && text == null && (type == ControlType.Button || type == ControlType.ListItem || type == ControlType.MenuItem || type == ControlType.Hyperlink || type == ControlType.TabItem || type == ControlType.TreeItem || type == ControlType.CheckBox || type == ControlType.RadioButton || type == ControlType.Image);
				var held = text != null ? text.DocumentRange.GetText(40_000) : value?.Current.Value;
				return (true, !refuses, false, held);
			});
			return task.Wait(TimeSpan.FromSeconds(2)) ? task.Result : (false, true, false, null);
		}
		catch (AggregateException) { return (false, true, false, null); }
	}

	static readonly Regex Space = new(@"\s+", RegexOptions.Compiled);

	/// Reports whether the text really arrived: true or false when the app lets us read the box, null when it doesn't.
	static JsonObject Typed(string text, string method, IntPtr target, string? before)
	{
		bool? arrived = null;
		var wanted = Space.Replace(text, "");
		for (var i = 0; i < 12 && arrived != true; i++)
		{
			Thread.Sleep(60);
			var now = Focused().text;
			if (now == null) break;
			if (now.Length >= 40_000) { arrived = null; break; } // too long to compare
			arrived = Space.Replace(now, "").Contains(wanted) && now != before;
		}
		return new JsonObject { ["typed"] = text.Length, ["method"] = method, ["verified"] = arrived, ["window"] = Windows.Describe(target) };
	}

	public static async Task<JsonNode?> Selection(long hwnd)
	{
		// 1. Accessibility first: read the selection without touching the clipboard.
		try
		{
			var text = await Task.Run(() =>
			{
				Blocked.RefuseFront(); // the focus is in the front window, whichever one was asked about
				var element = AutomationElement.FocusedElement;
				if (element != null && Secret.Is(element, element.Current.IsPassword)) return null;
				if (element != null && element.TryGetCurrentPattern(TextPattern.Pattern, out var pattern))
				{
					var ranges = ((TextPattern)pattern).GetSelection();
					if (ranges.Length > 0) return ranges[0].GetText(20000);
				}
				return "";
			}).WaitAsync(TimeSpan.FromSeconds(2));
			if (text == null) throw new UserFacing("That's a password box, so I don't read it.");
			Blocked.RefuseFront(); // nor did a blocked app come forward meanwhile
			if (!string.IsNullOrWhiteSpace(text)) return new JsonObject { ["text"] = Secret.Hide(text), ["method"] = "accessibility" };
		}
		catch (UserFacing) { throw; }
		catch (Exception) { }
		// 2. Copy, then put the user's clipboard text back. Refused if the clipboard holds files or images we'd lose.
		return Clipboard.CopySelection(hwnd);
	}

	internal static class Clipboard
	{
		const uint CF_UNICODETEXT = 13;

		/// The clipboard's text, for "read my clipboard" (the agent asks the owner first). Text only, at most 20,000 characters.
		public static JsonNode Peek()
		{
			var text = Secret.Hide(ReadText()) ?? "";
			return new JsonObject { ["text"] = text.Length > 20_000 ? text[..20_000] : text, ["length"] = text.Length };
		}
		static readonly uint[] Precious = [2, 8, 15, 17]; // bitmap, DIB, file drop, DIBV5

		static bool Open()
		{
			for (var i = 0; i < 20; i++)
			{
				if (Native.OpenClipboard(IntPtr.Zero)) return true;
				Thread.Sleep(25);
			}
			return false;
		}

		static string? ReadText()
		{
			if (!Open()) return null;
			try
			{
				if (!Native.IsClipboardFormatAvailable(CF_UNICODETEXT)) return null;
				var handle = Native.GetClipboardData(CF_UNICODETEXT);
				if (handle == IntPtr.Zero) return null;
				var pointer = Native.GlobalLock(handle);
				try { return Marshal.PtrToStringUni(pointer); } finally { Native.GlobalUnlock(handle); }
			}
			finally { Native.CloseClipboard(); }
		}

		static void WriteText(string? text, bool transient = false)
		{
			if (!Open()) return;
			try
			{
				Native.EmptyClipboard();
				if (text == null) return;
				var bytes = (text.Length + 1) * 2;
				var handle = Native.GlobalAlloc(0x0002 /* GMEM_MOVEABLE */, (UIntPtr)bytes);
				var pointer = Native.GlobalLock(handle);
				Marshal.Copy(text.ToCharArray(), 0, pointer, text.Length);
				Marshal.WriteInt16(pointer, text.Length * 2, 0);
				Native.GlobalUnlock(handle);
				Native.SetClipboardData(CF_UNICODETEXT, handle);
				if (transient)
				{
					// Yuna's own paste: kept out of Windows clipboard history, cloud clipboard and clipboard managers.
					SetDword("CanIncludeInClipboardHistory", 0);
					SetDword("CanUploadToCloudClipboard", 0);
					SetDword("ExcludeClipboardContentFromMonitorProcessing", 0);
				}
			}
			finally { Native.CloseClipboard(); }
		}

		static void SetDword(string format, int value)
		{
			var handle = Native.GlobalAlloc(0x0002, (UIntPtr)4);
			var pointer = Native.GlobalLock(handle);
			Marshal.WriteInt32(pointer, value);
			Native.GlobalUnlock(handle);
			Native.SetClipboardData(Native.RegisterClipboardFormat(format), handle);
		}

		// Only text (or nothing) can be put back exactly; with a picture or files on the clipboard Yuna types instead.
		public static bool CanRestore() => !Precious.Any(Native.IsClipboardFormatAvailable);

		public static void Paste(string text, IntPtr target)
		{
			var saved = ReadText();
			WriteText(text, transient: true);
			var ours = Native.GetClipboardSequenceNumber();
			if (Native.GetForegroundWindow() != target || Blocked.Of(target) != null)
			{
				WriteText(saved);
				Blocked.Refuse(target);
				throw new UserFacing("The window changed before I could type, so I didn't.");
			}
			Native.Send([Native.Key(0x11, false), Native.Key(0x56, false), Native.Key(0x56, true), Native.Key(0x11, true)]);
			Thread.Sleep(400); // the app reads the clipboard asynchronously; restoring sooner could paste the old text
			if (Native.GetClipboardSequenceNumber() == ours) WriteText(saved); // never overwrite something copied meanwhile
		}

		public static JsonNode CopySelection(long hwnd)
		{
			if (Precious.Any(Native.IsClipboardFormatAvailable))
				throw new UserFacing("Your clipboard holds a picture or files, and reading the selection would replace them. Copy the text yourself and ask again.");
			EnsureTarget(hwnd);
			WaitForModifiersUp();
			Blocked.RefuseFront();
			var saved = ReadText();
			var sequence = Native.GetClipboardSequenceNumber();
			Native.Send([Native.Key(0x11, false), Native.Key(0x43, false), Native.Key(0x43, true), Native.Key(0x11, true)]);
			string? copied = null;
			for (var i = 0; i < 25; i++)
			{
				Thread.Sleep(20);
				if (Native.GetClipboardSequenceNumber() != sequence) { copied = ReadText(); break; }
			}
			WriteText(saved);
			if (string.IsNullOrWhiteSpace(copied)) throw new UserFacing("Nothing is selected.");
			return new JsonObject { ["text"] = Secret.Hide(copied), ["method"] = "copy" };
		}
	}
}

// ------------------------------------------------------------------------------------------------ keys (push-to-talk)

static class Keys
{
	static bool Down(int vk) => (Native.GetAsyncKeyState(vk) & 0x8000) != 0;

	// Navigation keys only. Enter is allowed because the agent asks for it only inside specific app routines (a search
	// box), never after typing user text: dictation uses Shift+Enter for new lines and never presses Enter.
	static readonly Dictionary<string, ushort> Allowed = new()
	{
		["enter"] = 0x0D, ["escape"] = 0x1B, ["tab"] = 0x09, ["down"] = 0x28, ["up"] = 0x26, ["left"] = 0x25, ["right"] = 0x27,
	};

	public static JsonNode Press(string key, long hwnd)
	{
		if (!Allowed.TryGetValue(key, out var vk)) throw new UserFacing("That key isn't allowed.");
		if (hwnd != 0 && Native.GetForegroundWindow() != new IntPtr(hwnd) && !Windows.ForceForeground(new IntPtr(hwnd)))
			throw new UserFacing("I couldn't bring that window forward.");
		Blocked.RefuseFront();
		if (key == "enter") Launcher.RefuseEnter(Native.GetForegroundWindow());
		var extended = vk is 0x25 or 0x26 or 0x27 or 0x28;
		Native.Send([Native.Key(vk, false, extended), Native.Key(vk, true, extended)]);
		return new JsonObject { ["pressed"] = key, ["window"] = Windows.Describe(Native.GetForegroundWindow()) };
	}

	// Everyday combinations by what they do. Anything that closes, sends or opens a command prompt is not here: closing has
	// its own checked command (windows.close).
	static readonly Dictionary<string, ushort[]> Chords = new()
	{
		["copy"] = [0x11, 0x43], ["cut"] = [0x11, 0x58], ["paste"] = [0x11, 0x56], ["undo"] = [0x11, 0x5A], ["redo"] = [0x11, 0x59], ["select_all"] = [0x11, 0x41],
		["save"] = [0x11, 0x53], ["find"] = [0x11, 0x46], ["new"] = [0x11, 0x4E], ["print"] = [0x11, 0x50], ["bold"] = [0x11, 0x42], ["italic"] = [0x11, 0x49], ["underline"] = [0x11, 0x55],
		["new_tab"] = [0x11, 0x54], ["close_tab"] = [0x11, 0x57], ["reopen_tab"] = [0x11, 0x10, 0x54], ["next_tab"] = [0x11, 0x09], ["previous_tab"] = [0x11, 0x10, 0x09],
		["refresh"] = [0x74], ["back"] = [0x12, 0x25], ["forward"] = [0x12, 0x27], ["zoom_in"] = [0x11, 0xBB], ["zoom_out"] = [0x11, 0xBD], ["zoom_reset"] = [0x11, 0x30], ["full_screen"] = [0x7A],
		["enter"] = [0x0D], ["escape"] = [0x1B], ["tab"] = [0x09], ["shift_tab"] = [0x10, 0x09], ["space"] = [0x20], ["backspace"] = [0x08], ["delete"] = [0x2E], ["delete_word"] = [0x11, 0x08],
		["up"] = [0x26], ["down"] = [0x28], ["left"] = [0x25], ["right"] = [0x27], ["home"] = [0x24], ["end"] = [0x23], ["page_up"] = [0x21], ["page_down"] = [0x22],
		["document_start"] = [0x11, 0x24], ["document_end"] = [0x11, 0x23], ["start_menu"] = [0x5B], ["show_desktop"] = [0x5B, 0x44], ["task_view"] = [0x5B, 0x09], ["snap_left"] = [0x5B, 0x25], ["snap_right"] = [0x5B, 0x27],
		["notifications"] = [0x5B, 0x4E], ["quick_settings"] = [0x5B, 0x41], ["magnifier_off"] = [0x5B, 0x1B], ["quick_switcher"] = [0x11, 0x4B],
	};

	public static JsonNode Chord(string name, long hwnd)
	{
		if (!Chords.TryGetValue(name, out var keys)) throw new UserFacing("I don't have a shortcut for that.");
		if (hwnd != 0 && !Windows.ForceForeground(new IntPtr(hwnd))) throw new UserFacing("I couldn't bring that window forward, so I didn't press anything.");
		if (name != "magnifier_off") Blocked.RefuseFront(); // that one is Windows' own, whatever is in front
		if (name is "enter" or "space" or "paste") Launcher.RefuseEnter(Native.GetForegroundWindow());
		if (name is "copy" or "cut" && Secret.Focused()) throw new UserFacing("That's a password box, so I don't copy from it.");
		static bool Extended(ushort vk) => vk is >= 0x21 and <= 0x28 or 0x2E or 0x5B;
		Native.Send([.. keys.Select(k => Native.Key(k, false, Extended(k))), .. keys.Reverse().Select(k => Native.Key(k, true, Extended(k)))]);
		return new JsonObject { ["pressed"] = name, ["window"] = Windows.Describe(Native.GetForegroundWindow()) };
	}

	public static async Task<JsonNode?> Held(List<int> vks, int ms)
	{
		// Polling only for this short window: Yuna never installs a global keyboard hook.
		var watch = Stopwatch.StartNew();
		while (watch.ElapsedMilliseconds < ms)
		{
			if (!vks.All(Down)) return new JsonObject { ["held"] = false, ["released_after_ms"] = watch.ElapsedMilliseconds };
			await Task.Delay(10);
		}
		return new JsonObject { ["held"] = true };
	}

	public static async Task<JsonNode?> WaitRelease(List<int> vks, int timeoutMs)
	{
		var watch = Stopwatch.StartNew();
		while (watch.ElapsedMilliseconds < Math.Min(timeoutMs, 120_000))
		{
			if (!vks.All(Down)) return new JsonObject { ["released"] = true, ["held_ms"] = watch.ElapsedMilliseconds };
			await Task.Delay(10);
		}
		return new JsonObject { ["released"] = false, ["held_ms"] = watch.ElapsedMilliseconds };
	}
}

// ------------------------------------------------------------------------------------------------ UI Automation

static class Ui
{
	[DllImport("oleacc.dll")] static extern int AccessibleObjectFromWindow(IntPtr hwnd, uint id, ref Guid iid, [MarshalAs(UnmanagedType.IUnknown)] out object obj);
	[DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr parent, Native.EnumWindowsProc proc, IntPtr lParam);
	[DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr hwnd, StringBuilder name, int max);
	static readonly HashSet<IntPtr> Enabled = [];

	[ComImport, Guid("6d5140c1-7436-11ce-8034-00aa006009fa"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
	interface IServiceProvider { [PreserveSig] int QueryService(ref Guid service, ref Guid riid, out IntPtr obj); }
	static readonly Guid IAccessibleId = new("618736E0-3C3D-11CF-810C-00AA00389B71");
	static readonly Guid IAccessible2Id = new("E89F726E-C4F4-4c19-BB19-B647D7FA8478");

	// Chromium-based apps (Spotify, Teams, VS Code, WhatsApp) build their web accessibility tree only when an assistive
	// client shows up. Older builds have a render-widget child window whose MSAA object wakes it. Current Chromium and
	// CEF (Spotify 2026) have no such child: there the signal a screen reader gives is asking the window's IAccessible
	// for IAccessible2, which turns on the web tree within about 250 ms (measured on Spotify: 0 -> 193 elements).
	// Without this, UI Automation sees an empty "Document" and nothing in the app can be found or pressed.
	/// A web app can drop its tree and build a bare one again (WhatsApp, reopened from the tray): forget that it was woken.
	public static void ForgetWebAccessibility(IntPtr top) { lock (Enabled) Enabled.Remove(top); }

	public static bool IsWebWindow(IntPtr top)
	{
		var name = new StringBuilder(128);
		GetClassName(top, name, name.Capacity);
		var web = name.ToString().StartsWith("Chrome_WidgetWin");
		EnumChildWindows(top, (child, _) =>
		{
			GetClassName(child, name, name.Capacity);
			web |= name.ToString().StartsWith("Chrome_RenderWidgetHostHWND");
			return !web;
		}, IntPtr.Zero);
		return web;
	}

	public static bool EnableWebAccessibility(IntPtr top)
	{
		lock (Enabled) if (!Enabled.Add(top)) return false;
		var iid = IAccessibleId;
		var chromium = false;
		EnumChildWindows(top, (child, _) =>
		{
			var name = new StringBuilder(128);
			GetClassName(child, name, name.Capacity);
			if (name.ToString().StartsWith("Chrome_RenderWidgetHostHWND"))
			{
				chromium = true;
				AccessibleObjectFromWindow(child, 0xFFFFFFFC /* OBJID_CLIENT */, ref iid, out object _);
			}
			return true;
		}, IntPtr.Zero);
		var topClass = new StringBuilder(128);
		GetClassName(top, topClass, topClass.Capacity);
		if (chromium || topClass.ToString().StartsWith("Chrome_WidgetWin")) AnnounceAssistiveClient(top);
		return true;
	}

	// On a thread-pool (MTA) thread the cross-process IAccessible proxy doesn't answer for IServiceProvider, so this runs
	// on its own short-lived STA thread, as a screen reader's UI thread would.
	static void AnnounceAssistiveClient(IntPtr top)
	{
		var thread = new Thread(() => AskForIAccessible2(top)) { IsBackground = true, Name = "assistive client" };
		thread.SetApartmentState(ApartmentState.STA);
		thread.Start();
		thread.Join(2000);
	}

	static void AskForIAccessible2(IntPtr top)
	{
		try
		{
			var iid = IAccessibleId;
			if (AccessibleObjectFromWindow(top, 0xFFFFFFFC /* OBJID_CLIENT */, ref iid, out object accessible) != 0 || accessible is not IServiceProvider provider) return;
			var ia2 = IAccessible2Id;
			if (provider.QueryService(ref ia2, ref ia2, out var pointer) == 0 && pointer != IntPtr.Zero) Marshal.Release(pointer);
		}
		catch (Exception error) when (error is COMException or InvalidCastException) { } // not Chromium after all: nothing to wake
	}

	public static async Task<JsonNode?> Find(JsonObject a)
	{
		var process = a.Str("process");
		var needle = a.Str("name");
		var type = a.Str("control_type");
		var invoke = a.Bool("invoke");
		var index = (int)a.Num("index", 0);
		var max = Math.Clamp((int)a.Num("max", 10), 1, 50);
		if (string.IsNullOrWhiteSpace(process)) throw new UserFacing("Which app?");
		var windows = Windows.TopLevel().Where(w => w.process.Equals(process, StringComparison.OrdinalIgnoreCase)).ToList();
		if (windows.Count == 0) throw new UserFacing($"{process} has no open window.");
		var fresh = false;
		foreach (var window in windows) fresh |= EnableWebAccessibility(window.hwnd);
		if (fresh) await Task.Delay(700); // the tree is built asynchronously
		ControlType? controlType = type switch
		{
			"button" => ControlType.Button,
			"list_item" => ControlType.ListItem,
			"edit" => ControlType.Edit,
			"combo_box" => ControlType.ComboBox,
			"row" => ControlType.DataItem,
			"link" => ControlType.Hyperlink,
			"menu_item" => ControlType.MenuItem,
			"tab_item" => ControlType.TabItem,
			"" => null,
			_ => throw new UserFacing("Unsupported control type."),
		};
		var needleLower = needle.ToLowerInvariant();
		var results = await Task.Run(() =>
		{
			var matches = new List<AutomationElement>();
			foreach (var window in windows)
			{
				var root = AutomationElement.FromHandle(window.hwnd);
				Condition condition = controlType != null ? new PropertyCondition(AutomationElement.ControlTypeProperty, controlType) : Condition.TrueCondition;
				foreach (AutomationElement element in root.FindAll(TreeScope.Descendants, condition))
				{
					string name;
					try { name = element.Current.Name ?? ""; } catch { continue; }
					if (needleLower.Length == 0 || name.ToLowerInvariant().Contains(needleLower)) matches.Add(element);
					if (matches.Count >= 200) break;
				}
			}
			return matches;
		}).WaitAsync(TimeSpan.FromSeconds(8));
		var array = new JsonArray();
		foreach (var element in results.Take(max))
		{
			try
			{
				var c = element.Current;
				array.Add(new JsonObject { ["name"] = Windows.Clip(Secret.Hide(c.Name) ?? "", 160), ["control_type"] = c.ControlType.ProgrammaticName.Replace("ControlType.", ""), ["enabled"] = c.IsEnabled });
			}
			catch { }
		}
		var response = new JsonObject { ["matches"] = array, ["count"] = results.Count };
		var setValue = a["set_value"]?.GetValueKind() == JsonValueKind.String ? a.Str("set_value") : null;
		if (setValue != null || invoke) foreach (var window in windows) Launcher.Refuse(window.hwnd);
		if (setValue != null)
		{
			if (index >= results.Count) throw new UserFacing("I couldn't find that field.");
			var element = results[index];
			if (Secret.Is(element, element.Current.IsPassword)) throw new UserFacing("That's a password field; I don't type into those.");
			element.SetFocus();
			if (element.TryGetCurrentPattern(ValuePattern.Pattern, out var vp) && !((ValuePattern)vp).Current.IsReadOnly) ((ValuePattern)vp).SetValue(setValue);
			else throw new UserFacing("That field can't be filled through accessibility.");
			response["value_set"] = true;
		}
		if (invoke)
		{
			if (index >= results.Count) throw new UserFacing("I couldn't find that control.");
			var element = results[index];
			if (element.TryGetCurrentPattern(InvokePattern.Pattern, out var pattern)) ((InvokePattern)pattern).Invoke();
			else if (element.TryGetCurrentPattern(SelectionItemPattern.Pattern, out var selection)) ((SelectionItemPattern)selection).Select();
			else throw new UserFacing("That control can't be pressed through accessibility.");
			response["invoked"] = Windows.Clip(element.Current.Name, 160);
		}
		return response;
	}
}


// ------------------------------------------------------------------------------------------------ OCR

// Reads the text in one window with Windows' built-in OCR (Windows.Media.Ocr): on this PC, no model, no network.
// Coordinates are physical screen pixels (this process is per-monitor DPI aware). Yuna's own windows are excluded from
// screen capture by the shell, so they never appear in the result.
static class Ocr
{
	[StructLayout(LayoutKind.Sequential)] struct RECT { public int Left, Top, Right, Bottom; }
	[StructLayout(LayoutKind.Sequential)]
	struct BITMAPINFOHEADER { public uint biSize; public int biWidth, biHeight; public ushort biPlanes, biBitCount; public uint biCompression, biSizeImage; public int biXPelsPerMeter, biYPelsPerMeter; public uint biClrUsed, biClrImportant; }
	[DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(IntPtr hwnd, int attribute, out RECT value, int size);
	[DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr hwnd, out RECT rect);
	[DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr hwnd);
	[DllImport("user32.dll")] static extern int ReleaseDC(IntPtr hwnd, IntPtr dc);
	[DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
	[DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleBitmap(IntPtr dc, int w, int h);
	[DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc, IntPtr obj);
	[DllImport("gdi32.dll")] static extern bool BitBlt(IntPtr dst, int x, int y, int w, int h, IntPtr src, int sx, int sy, uint rop);
	[DllImport("gdi32.dll")] static extern int GetDIBits(IntPtr dc, IntPtr bmp, uint start, uint lines, byte[] bits, ref BITMAPINFOHEADER info, uint usage);
	[DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr obj);
	[DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
	const int DWMWA_EXTENDED_FRAME_BOUNDS = 9;
	const uint SRCCOPY = 0x00CC0020, CAPTUREBLT = 0x40000000;

	public static async Task<JsonNode?> Read(long hwndValue)
	{
		var hwnd = hwndValue != 0 ? new IntPtr(hwndValue) : Native.GetForegroundWindow();
		if (hwnd == IntPtr.Zero || !Native.IsWindow(hwnd) || Native.IsIconic(hwnd)) throw new UserFacing("That window isn't showing, so I can't read it.");
		if (DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, out var r, Marshal.SizeOf<RECT>()) != 0) GetWindowRect(hwnd, out r);
		int w = Math.Clamp(r.Right - r.Left, 1, 8000), h = Math.Clamp(r.Bottom - r.Top, 1, 8000);
		var engine = global::Windows.Media.Ocr.OcrEngine.TryCreateFromUserProfileLanguages() ?? throw new UserFacing("Windows OCR isn't available for your language.");
		var pixels = Capture(r.Left, r.Top, w, h);
		var scale = Math.Min(1.0, global::Windows.Media.Ocr.OcrEngine.MaxImageDimension / (double)Math.Max(w, h));
		using var bitmap = global::Windows.Graphics.Imaging.SoftwareBitmap.CreateCopyFromBuffer(
			System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions.AsBuffer(pixels),
			global::Windows.Graphics.Imaging.BitmapPixelFormat.Bgra8, w, h, global::Windows.Graphics.Imaging.BitmapAlphaMode.Premultiplied);
		if (scale < 1.0) throw new UserFacing("That window is too large to read.");
		var result = await engine.RecognizeAsync(bitmap);
		var lines = new JsonArray();
		foreach (var line in result.Lines.Take(400))
		{
			if (line.Words.Count == 0) continue;
			double left = line.Words.Min(x => x.BoundingRect.X), top = line.Words.Min(x => x.BoundingRect.Y);
			double right = line.Words.Max(x => x.BoundingRect.X + x.BoundingRect.Width), bottom = line.Words.Max(x => x.BoundingRect.Y + x.BoundingRect.Height);
			lines.Add(new JsonObject { ["text"] = line.Text.Length > 300 ? line.Text[..300] : line.Text, ["x"] = (int)(r.Left + left), ["y"] = (int)(r.Top + top), ["w"] = (int)(right - left), ["h"] = (int)(bottom - top) });
		}
		return new JsonObject { ["lines"] = lines, ["window"] = new JsonObject { ["x"] = r.Left, ["y"] = r.Top, ["w"] = w, ["h"] = h } };
	}

	internal static byte[] Capture(int x, int y, int w, int h)
	{
		var screen = GetDC(IntPtr.Zero);
		var memory = CreateCompatibleDC(screen);
		var bmp = CreateCompatibleBitmap(screen, w, h);
		var old = SelectObject(memory, bmp);
		try
		{
			if (!BitBlt(memory, 0, 0, w, h, screen, x, y, SRCCOPY | CAPTUREBLT)) throw new UserFacing("I couldn't capture that window.");
			var info = new BITMAPINFOHEADER { biSize = (uint)Marshal.SizeOf<BITMAPINFOHEADER>(), biWidth = w, biHeight = -h, biPlanes = 1, biBitCount = 32 };
			var bits = new byte[w * h * 4];
			SelectObject(memory, old);
			if (GetDIBits(memory, bmp, 0, (uint)h, bits, ref info, 0) == 0) throw new UserFacing("I couldn't capture that window.");
			for (var i = 3; i < bits.Length; i += 4) bits[i] = 255; // opaque
			return bits;
		}
		finally
		{
			DeleteObject(bmp);
			DeleteDC(memory);
			ReleaseDC(IntPtr.Zero, screen);
		}
	}
}
