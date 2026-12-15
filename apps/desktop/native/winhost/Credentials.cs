// The credential broker. Sign-ins are kept in Windows Credential Manager (encrypted by Windows for this user). A
// password goes from Windows' own sign-in prompt into the vault, and from the vault straight into a password box. It is
// never returned to the shell, the agent, a model or a log: callers see only site names and account names.
//
// The site a sign-in belongs to is checked here against the address of the page that holds the password box, read from
// the browser itself. A look-alike page can't receive a password, whatever the agent was told.
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace Yuna.WinHost;

static class Credentials
{
	const string Prefix = "Yuna:";
	const uint Generic = 1, KeptOnThisPc = 2;

	[StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
	struct CREDENTIAL
	{
		public uint Flags, Type;
		public string TargetName;
		public string? Comment;
		public long LastWritten;
		public uint BlobSize;
		public IntPtr Blob;
		public uint Persist, AttributeCount;
		public IntPtr Attributes;
		public string? TargetAlias;
		public string? UserName;
	}

	[StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
	struct CREDUI_INFO { public int cbSize; public IntPtr hwndParent; public string pszMessageText, pszCaptionText; public IntPtr hbmBanner; }

	[DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool CredEnumerate(string filter, uint flags, out uint count, out IntPtr credentials);
	[DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool CredRead(string target, uint type, uint flags, out IntPtr credential);
	[DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool CredWrite(ref CREDENTIAL credential, uint flags);
	[DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool CredDelete(string target, uint type, uint flags);
	[DllImport("advapi32.dll")] static extern void CredFree(IntPtr buffer);
	[DllImport("credui.dll", CharSet = CharSet.Unicode)] static extern int CredUIPromptForWindowsCredentials(ref CREDUI_INFO info, int error, ref uint package, IntPtr inBuffer, uint inSize, out IntPtr outBuffer, out uint outSize, ref bool save, uint flags);
	[DllImport("credui.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool CredUnPackAuthenticationBuffer(uint flags, IntPtr buffer, uint size, StringBuilder user, ref uint userLength, StringBuilder domain, ref uint domainLength, StringBuilder password, ref uint passwordLength);
	[DllImport("credui.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool CredPackAuthenticationBuffer(uint flags, string user, string password, IntPtr buffer, ref uint size);
	[DllImport("ole32.dll")] static extern void CoTaskMemFree(IntPtr pointer);

	static string Site(string text)
	{
		var site = text.Trim().ToLowerInvariant();
		if (Uri.TryCreate(site, UriKind.Absolute, out var parsed) && parsed.Host.Length > 0) site = parsed.Host;
		if (site.StartsWith("www.")) site = site[4..];
		if (!Regex.IsMatch(site, @"^[\w.-]{1,120}$")) throw new UserFacing("That isn't a website or app name I can save a sign-in for.");
		return site;
	}

	static string Target(string site, string account) => $"{Prefix}{Site(site)}:{account.Trim()}";

	/// Saved sign-ins: the site and the account name of each. Never a password.
	public static JsonNode List(string site)
	{
		var wanted = site.Length > 0 ? Site(site) : "";
		var array = new JsonArray();
		if (!CredEnumerate(Prefix + "*", 0, out var count, out var list)) return new JsonObject { ["accounts"] = array };
		try
		{
			for (var i = 0; i < count; i++)
			{
				var credential = Marshal.PtrToStructure<CREDENTIAL>(Marshal.ReadIntPtr(list, i * IntPtr.Size));
				var host = credential.TargetName[Prefix.Length..].Split(':')[0];
				if (wanted.Length > 0 && !SameSite(wanted, host)) continue;
				array.Add(new JsonObject { ["site"] = host, ["account"] = credential.UserName, ["saved"] = DateTime.FromFileTimeUtc(credential.LastWritten).ToString("o") });
			}
		}
		finally { CredFree(list); }
		return new JsonObject { ["accounts"] = array };
	}

	/// The page's host must be the saved site or a subdomain of it (accounts.google.com for google.com), never the reverse.
	static bool SameSite(string page, string saved) => page == saved || page.EndsWith("." + saved, StringComparison.Ordinal);

	/// Windows' own sign-in prompt: the owner types the password there. Yuna passes it straight to the vault.
	public static JsonNode Save(string site, string account)
	{
		var host = Site(site);
		IntPtr input = IntPtr.Zero, output = IntPtr.Zero;
		uint inputSize = 0, outputSize = 0, package = 0;
		if (account.Length > 0)
		{
			CredPackAuthenticationBuffer(0, account, "", IntPtr.Zero, ref inputSize);
			input = Marshal.AllocCoTaskMem((int)inputSize);
			if (!CredPackAuthenticationBuffer(0, account, "", input, ref inputSize)) inputSize = 0;
		}
		var info = new CREDUI_INFO { cbSize = Marshal.SizeOf<CREDUI_INFO>(), hwndParent = Native.GetForegroundWindow(), pszCaptionText = $"Save your {host} sign-in", pszMessageText = $"Yuna will use it only on {host}. It is kept in Windows Credential Manager on this PC." };
		var keep = false;
		try
		{
			var code = CredUIPromptForWindowsCredentials(ref info, 0, ref package, input, inputSize, out output, out outputSize, ref keep, 1 /* plain user name and password */);
			if (code != 0) return new JsonObject { ["saved"] = false };
			uint userLength = 514, domainLength = 338, passwordLength = 514;
			var user = new StringBuilder((int)userLength);
			var domain = new StringBuilder((int)domainLength);
			var password = new StringBuilder((int)passwordLength);
			try
			{
				if (!CredUnPackAuthenticationBuffer(0, output, outputSize, user, ref userLength, domain, ref domainLength, password, ref passwordLength)) throw new UserFacing("Windows couldn't read that sign-in, so nothing was saved.");
				if (user.Length == 0 || password.Length == 0) throw new UserFacing("The name or password was empty, so nothing was saved.");
				Write(host, user.ToString(), password.ToString());
			}
			finally { password.Clear(); }
			return new JsonObject { ["saved"] = true, ["site"] = host, ["account"] = user.ToString() };
		}
		finally
		{
			if (input != IntPtr.Zero) CoTaskMemFree(input);
			if (output != IntPtr.Zero) { for (var i = 0; i < outputSize; i++) Marshal.WriteByte(output, i, 0); CoTaskMemFree(output); }
		}
	}

	static void Write(string host, string account, string password)
	{
		var bytes = Encoding.Unicode.GetBytes(password);
		var blob = Marshal.AllocHGlobal(bytes.Length);
		try
		{
			Marshal.Copy(bytes, 0, blob, bytes.Length);
			var credential = new CREDENTIAL { Type = Generic, TargetName = Target(host, account), UserName = account, Blob = blob, BlobSize = (uint)bytes.Length, Persist = KeptOnThisPc, Comment = "Saved for Yuna by you" };
			if (!CredWrite(ref credential, 0)) throw new UserFacing($"Windows didn't save it (code {Marshal.GetLastWin32Error()}).");
		}
		finally
		{
			for (var i = 0; i < bytes.Length; i++) Marshal.WriteByte(blob, i, 0);
			Marshal.FreeHGlobal(blob);
			Array.Clear(bytes);
		}
	}

	public static JsonNode Forget(string site, string account)
	{
		if (!CredDelete(Target(site, account), Generic, 0)) throw new UserFacing("I don't have that sign-in saved.");
		return new JsonObject { ["forgotten"] = true };
	}

	/// Writes a saved password into the password box `reference`, only if that box is on the site the sign-in is for.
	public static JsonNode Fill(string reference, string site, string account)
	{
		var (box, pages, window) = Interface.PasswordBox(reference);
		var host = Site(site);
		// The outermost document is always real: a web page can fake one inside itself, never around itself. Some browsers
		// (Vivaldi) are drawn by a page of their own, with unnamed containers between it and the website.
		var browserUi = pages.Count > 0 && pages[^1].StartsWith("chrome-extension://mpognobbkildjkofajifpdfhcoklimli/", StringComparison.Ordinal) && Native.Owner(window).process.Equals("vivaldi", StringComparison.OrdinalIgnoreCase);
		if (browserUi) pages.RemoveAt(pages.Count - 1);
		while (browserUi && pages.Count > 0 && pages[^1].Length == 0) pages.RemoveAt(pages.Count - 1);
		if (pages.Count > 0 ? pages[^1].Length == 0 : browserUi) throw new UserFacing("I can't tell which website that password box is on, so I didn't fill it.");
		foreach (var url in pages.Where(p => p.Length > 0)) // the page and every page that frames it must be that site
		{
			if (Regex.IsMatch(url, @"\s") || !Uri.TryCreate(url, UriKind.Absolute, out var page) || page.UserInfo.Length > 0) throw new UserFacing("I can't tell which website that password box is on, so I didn't fill it.");
			var local = page.Host is "localhost" or "127.0.0.1";
			if (page.Scheme != "https" && !local) throw new UserFacing("This page isn't secure (no https), so I won't put your password in it.");
			if (!SameSite(Site(page.Host), host)) throw new UserFacing($"This page is on {page.Host}, not {host}, so I won't put your {host} password in it.");
		}
		if (pages.Count == 0 && !browserUi && !Native.Owner(window).process.Equals(host, StringComparison.OrdinalIgnoreCase)) throw new UserFacing($"That sign-in is for {host}, not this app, so I didn't use it.");
		if (!CredRead(Target(host, account), Generic, 0, out var pointer)) throw new UserFacing("I don't have that sign-in saved.");
		try
		{
			var credential = Marshal.PtrToStructure<CREDENTIAL>(pointer);
			Interface.WritePassword(box, window, Marshal.PtrToStringUni(credential.Blob, (int)credential.BlobSize / 2) ?? "");
		}
		finally { CredFree(pointer); }
		return new JsonObject { ["filled"] = true, ["account"] = account };
	}
}
