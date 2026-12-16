// Two rules that hold whatever the agent asks for:
//  - a password stays unreadable for as long as this helper runs, even if a page's "show password" button turns its box
//    into an ordinary one or swaps it for another;
//  - Yuna never runs a command by typing it: places where typed text plus Enter starts something (Start search, the Run
//    box, a terminal) take no Enter, no clicks on results and no text with a line break.
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Windows.Automation;

namespace Yuna.WinHost;

static class Secret
{
	static readonly object Gate = new();
	static readonly HashSet<string> Boxes = [];
	static readonly Dictionary<string, int> Used = []; // keyed hashes of the passwords filled in, with their length; never the passwords
	static readonly byte[] Key = RandomNumberGenerator.GetBytes(32);

	static string Id(AutomationElement e) => string.Join('.', e.GetRuntimeId());
	static string Hash(string text) => Convert.ToHexString(HMACSHA256.HashData(Key, Encoding.Unicode.GetBytes(text)));

	/// True for a password box, now or at any time since the helper started. Unsure counts as yes.
	public static bool Is(AutomationElement e, bool password)
	{
		try
		{
			var id = Id(e);
			lock (Gate) { if (password) Boxes.Add(id); return password || Boxes.Contains(id); }
		}
		catch (Exception error) when (error is InvalidOperationException or COMException) { return true; }
	}

	/// The same memory for elements seen through Windows' own client (Embedded.cs): runtime ids are the same numbers there.
	public static bool Is(Interop.UIAutomationClient.IUIAutomationElement e, bool password)
	{
		try
		{
			var id = string.Join('.', e.GetRuntimeId());
			lock (Gate) { if (password) Boxes.Add(id); return password || Boxes.Contains(id); }
		}
		catch (Exception error) when (error is InvalidOperationException or COMException or InvalidCastException) { return true; }
	}

	public static void Filled(AutomationElement box, string secret)
	{
		Is(box, true);
		if (secret.Length > 0) lock (Gate) Used[Hash(secret)] = secret.Length;
	}

	/// The text with any password that was filled in here taken out, also from the middle of longer text.
	public static string? Hide(string? text)
	{
		if (string.IsNullOrEmpty(text)) return text;
		lock (Gate)
		{
			foreach (var length in Used.Values.Distinct().OrderDescending().ToList()) // the longest first, so one inside another leaves nothing
				for (var i = 0; i + length <= text.Length; i++)
					if (Used.ContainsKey(Hash(text.Substring(i, length)))) text = text[..i] + "•••" + text[(i + length)..];
		}
		return text;
	}

	/// Whether the cursor is in a password box right now.
	public static bool Focused()
	{
		try { return AutomationElement.FocusedElement is { } e && Is(e, e.Current.IsPassword); } catch (Exception error) when (error is InvalidOperationException or COMException) { return false; }
	}
}

static class Launcher
{
	[DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr hwnd, StringBuilder name, int max);
	static readonly HashSet<string> Shells = new(StringComparer.OrdinalIgnoreCase) { "SearchHost", "SearchApp", "SearchUI", "StartMenuExperienceHost", "ShellExperienceHost", "WindowsTerminal", "WindowsTerminalPreview", "alacritty", "wezterm-gui", "kitty", "Hyper", "Tabby", "putty", "kitty_portable", "ConEmu", "ConEmu64", "mobaxterm", "rio", "ghostty", "OpenConsole", "conhost", "cmd", "wt", "mintty", "PowerToys.PowerLauncher", "PowerToys.Run", "Microsoft.CmdPal.UI" };

	/// Whether typed text plus Enter in this window could start a program.
	public static bool Is(IntPtr hwnd)
	{
		if (hwnd == IntPtr.Zero) return false;
		var name = new StringBuilder(128);
		GetClassName(hwnd, name, name.Capacity);
		var kind = name.ToString();
		var process = Native.Owner(hwnd).process;
		return kind is "ConsoleWindowClass" or "CASCADIA_HOSTING_WINDOW_CLASS" or "PseudoConsoleWindow" || Shells.Contains(process)
			|| kind == "#32770" && process.Equals("explorer", StringComparison.OrdinalIgnoreCase); // the Run box
	}

	static readonly HashSet<string> Editors = new(StringComparer.OrdinalIgnoreCase) { "Code", "Code - Insiders", "VSCodium", "Cursor", "Windsurf", "devenv", "idea64", "pycharm64", "webstorm64", "rider64", "studio64", "clion64", "goland64", "phpstorm64" };

	/// Whether this point is in a terminal: a window of its own, or a panel inside a code editor. An editor has to show
	/// what is there: where it won't say, the point counts as a terminal.
	public static bool At(IntPtr window, int x, int y)
	{
		if (Is(window)) return true;
		var editor = Editors.Contains(Native.Owner(window).process);
		try
		{
			var looking = Task.Run(() =>
			{
				if (editor && Ui.EnableWebAccessibility(window)) Thread.Sleep(900); // the first time, its contents take a moment to appear
				var page = false; // whether the editor's own contents were reached, not just the frame around them
				var depth = 0;
				var e = AutomationElement.FromPoint(new System.Windows.Point(x, y));
				// Up to the window, not including it: a document or folder called "Terminal…" names its window too.
				for (; e != null && depth < 60 && e.Current.ControlType != ControlType.Window; depth++, e = TreeWalker.RawViewWalker.GetParent(e))
				{
					if (e.Current.ClassName.Contains("xterm", StringComparison.OrdinalIgnoreCase) || e.Current.Name.StartsWith("Terminal", StringComparison.OrdinalIgnoreCase)) return true;
					page |= depth > 0 && e.Current.ControlType == ControlType.Document; // the bare document is an empty frame, not its contents
				}
				return editor && (!page || depth >= 60);
			});
			return looking.Wait(TimeSpan.FromSeconds(3)) ? looking.Result : editor;
		}
		catch (Exception) { return editor; }
	}

	/// For Enter and text with a line break: also Explorer's address bar and the terminal inside a code editor.
	public static void RefuseEnter(IntPtr hwnd)
	{
		Refuse(hwnd);
		try
		{
			if (AutomationElement.FocusedElement is not { } e) return;
			var explorer = Native.Owner(hwnd).process.Equals("explorer", StringComparison.OrdinalIgnoreCase) && e.Current.ControlType == ControlType.Edit;
			var terminal = e.Current.ClassName.Contains("xterm", StringComparison.OrdinalIgnoreCase) || e.Current.Name.StartsWith("Terminal", StringComparison.OrdinalIgnoreCase);
			if (explorer || terminal) throw new UserFacing(Why);
		}
		catch (Exception error) when (error is InvalidOperationException or COMException) { }
	}

	public const string Why = "That could start a program from typed text, so I leave that step to you. Say open and the app's name, and I'll open it.";

	public static void Refuse(IntPtr hwnd)
	{
		if (Is(hwnd)) throw new UserFacing(Why);
	}
}
