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
	static readonly HashSet<string> Used = []; // keyed hashes of the passwords filled in; never the passwords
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

	public static void Filled(AutomationElement box, string secret)
	{
		Is(box, true);
		lock (Gate) Used.Add(Hash(secret));
	}

	/// The text, unless it is a password that was filled in here.
	public static string? Hide(string? text)
	{
		if (string.IsNullOrEmpty(text) || text.Length > 600) return text;
		lock (Gate) return Used.Count > 0 && Used.Contains(Hash(text.Trim('\r', '\n'))) ? "" : text;
	}
}

static class Launcher
{
	[DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr hwnd, StringBuilder name, int max);
	static readonly HashSet<string> Shells = new(StringComparer.OrdinalIgnoreCase) { "SearchHost", "SearchApp", "SearchUI", "StartMenuExperienceHost", "ShellExperienceHost", "WindowsTerminal", "OpenConsole", "conhost", "cmd", "wt", "mintty", "PowerToys.PowerLauncher", "PowerToys.Run", "Microsoft.CmdPal.UI" };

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

	public static void Refuse(IntPtr hwnd)
	{
		if (Is(hwnd)) throw new UserFacing("That could start a program from typed text, so I leave that step to you. Say open and the app's name, and I'll open it.");
	}
}
