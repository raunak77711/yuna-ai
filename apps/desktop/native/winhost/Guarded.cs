// File, clipboard and window operations that change things. Each one:
// - refuses protected places (Guard): Windows, installed programs, ProgramData, app data, credential folders, boot and
//   recovery folders, drive roots and the user folder itself, also when reached through a link or junction;
// - never deletes permanently: "recycle" goes to the Recycle Bin, and only on fixed drives (removable and network
//   drives have no Recycle Bin, so Windows would delete for good);
// - never replaces an existing file or folder;
// - checks the filesystem afterwards and reports failure if the change didn't really happen.
// The agent asks the owner first (with the exact path); the shell re-checks the path too. This is the last check.
using System.IO;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Microsoft.VisualBasic.FileIO;

namespace Yuna.WinHost;

static class Guard
{
	static readonly StringComparison Ignore = StringComparison.OrdinalIgnoreCase;
	static readonly string[] CredentialFolders = [".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker", ".config\\gcloud"];
	static readonly string[] SystemFolders = ["$Recycle.Bin", "System Volume Information", "Recovery", "Boot", "PerfLogs", "Config.Msi"];

	public static string Normal(string path) => System.IO.Path.TrimEndingDirectorySeparator(System.IO.Path.GetFullPath(path));

	public static bool Inside(string child, string parent)
	{
		var c = Normal(child);
		var p = Normal(parent);
		return c.Equals(p, Ignore) || c.StartsWith(p + "\\", Ignore);
	}

	static IEnumerable<(string Root, string Reason)> Roots(string full)
	{
		var home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
		yield return (Environment.GetFolderPath(Environment.SpecialFolder.Windows), "Windows system files");
		foreach (var p in new[] { Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), Environment.GetEnvironmentVariable("ProgramW6432") ?? "" })
			if (p.Length > 0) yield return (p, "installed programs");
		yield return (Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "shared program data");
		yield return (System.IO.Path.Combine(home, "AppData"), "app data");
		foreach (var f in CredentialFolders) yield return (System.IO.Path.Combine(home, f), "credentials");
		var drive = System.IO.Path.GetPathRoot(full) ?? "";
		foreach (var f in SystemFolders) yield return (System.IO.Path.Combine(drive, f), "Windows boot and recovery data");
		yield return (System.IO.Path.Combine(drive, "pagefile.sys"), "Windows system files");
		yield return (System.IO.Path.Combine(drive, "hiberfil.sys"), "Windows system files");
	}

	/// The full path, if Yuna may change it; otherwise a UserFacing refusal saying why.
	public static string Check(string path, int depth = 0)
	{
		if (!Regex.IsMatch(path ?? "", @"^[a-zA-Z]:[\\/]")) throw new UserFacing("I only work with full paths on this PC's own drives.");
		var full = Normal(path!);
		if (full.Length <= 3) throw new UserFacing("A whole drive is protected, so I won't touch it.");
		if (full.Equals(Normal(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile)), Ignore))
			throw new UserFacing("Your user folder itself is protected, so I won't touch it.");
		if (full.Split('\\').Skip(1).Any(part => Regex.IsMatch(part, @"^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$", RegexOptions.IgnoreCase)))
			throw new UserFacing("That's a device name, not a file.");
		foreach (var (root, reason) in Roots(full))
			if (Inside(full, root)) throw new UserFacing($"That's in a protected place ({reason}), so I won't touch it.");
		// A link or junction is judged by where it really leads, at every level of the path.
		if (depth < 8)
		{
			for (var dir = full; !string.IsNullOrEmpty(dir); dir = System.IO.Path.GetDirectoryName(dir))
			{
				FileSystemInfo info = Directory.Exists(dir) ? new DirectoryInfo(dir) : new FileInfo(dir);
				if (!info.Exists || (info.Attributes & FileAttributes.ReparsePoint) == 0) continue;
				var target = info.ResolveLinkTarget(true);
				if (target != null) Check(target.FullName, depth + 1);
			}
		}
		return full;
	}
}

static class FileOps
{
	static bool Exists(string path) => File.Exists(path) || Directory.Exists(path);

	public static JsonNode Info(string path)
	{
		var full = Guard.Check(path);
		if (Directory.Exists(full))
		{
			var items = Directory.EnumerateFileSystemEntries(full).Take(10_001).Count();
			return new JsonObject { ["path"] = full, ["exists"] = true, ["kind"] = "folder", ["items"] = items, ["name"] = System.IO.Path.GetFileName(full) };
		}
		if (File.Exists(full))
		{
			var info = new FileInfo(full);
			return new JsonObject { ["path"] = full, ["exists"] = true, ["kind"] = "file", ["size"] = info.Length, ["modified"] = info.LastWriteTimeUtc.ToString("o"), ["name"] = info.Name };
		}
		return new JsonObject { ["path"] = full, ["exists"] = false };
	}

	public static JsonNode Move(string source, string destinationFolder)
	{
		var src = Guard.Check(source);
		var folder = Guard.Check(Opener.KnownFolderPath(destinationFolder) ?? destinationFolder);
		if (!Exists(src)) throw new UserFacing("That file isn't there any more, so nothing was moved.");
		if (!Directory.Exists(folder)) throw new UserFacing("The folder to move it to doesn't exist.");
		var target = Guard.Check(System.IO.Path.Combine(folder, System.IO.Path.GetFileName(src)));
		if (Directory.Exists(src) && Guard.Inside(folder, src)) throw new UserFacing("A folder can't be moved into itself.");
		if (Exists(target)) throw new UserFacing($"There's already something called {System.IO.Path.GetFileName(src)} there. I didn't replace it.");
		if (Directory.Exists(src)) FileSystem.MoveDirectory(src, target, overwrite: false);
		else File.Move(src, target, overwrite: false);
		if (!Exists(target) || Exists(src)) throw new UserFacing("The move didn't complete. Check both folders.");
		return new JsonObject { ["moved"] = true, ["from"] = src, ["to"] = target };
	}

	public static JsonNode CreateFolder(string inFolder, string name)
	{
		name = name.Trim();
		if (name.Length is 0 or > 120 || name is "." or ".." || name.IndexOfAny(System.IO.Path.GetInvalidFileNameChars()) >= 0 || name.EndsWith('.'))
			throw new UserFacing("That isn't a name a folder can have.");
		var parentFolder = Guard.Check(Opener.KnownFolderPath(inFolder) ?? inFolder);
		var full = Guard.Check(System.IO.Path.Combine(parentFolder, name));
		if (Exists(full)) throw new UserFacing("Something with that name is already there.");
		var parent = System.IO.Path.GetDirectoryName(full);
		if (parent == null || !Directory.Exists(parent)) throw new UserFacing("The folder to create it in doesn't exist.");
		Directory.CreateDirectory(full);
		if (!Directory.Exists(full)) throw new UserFacing("The folder wasn't created.");
		return new JsonObject { ["created"] = full };
	}

	public static JsonNode Recycle(string path, bool recursive)
	{
		var full = Guard.Check(path);
		if (!Exists(full)) throw new UserFacing("That isn't there any more, so nothing was recycled.");
		var drive = new DriveInfo(System.IO.Path.GetPathRoot(full)!);
		if (drive.DriveType != DriveType.Fixed)
			throw new UserFacing("That drive has no Recycle Bin, so recycling would delete it for good. I didn't touch it.");
		if (Directory.Exists(full))
		{
			if (!recursive && Directory.EnumerateFileSystemEntries(full).Any()) throw new UserFacing("That folder isn't empty.");
			FileSystem.DeleteDirectory(full, UIOption.OnlyErrorDialogs, RecycleOption.SendToRecycleBin, UICancelOption.ThrowException);
		}
		else FileSystem.DeleteFile(full, UIOption.OnlyErrorDialogs, RecycleOption.SendToRecycleBin, UICancelOption.ThrowException);
		if (Exists(full)) throw new UserFacing("It's still there; recycling didn't complete.");
		return new JsonObject { ["recycled"] = full };
	}
}

static class WindowState
{
	public static JsonNode Set(long hwnd, string state)
	{
		var handle = new IntPtr(hwnd);
		if (hwnd == 0 || !Native.IsWindow(handle)) throw new UserFacing("That window isn't open any more.");
		var command = state switch { "minimize" => 6, "maximize" => 3, "restore" => 9, _ => throw new UserFacing("I can minimise, maximise or restore a window.") };
		Native.ShowWindow(handle, command);
		Thread.Sleep(150);
		var done = state switch { "minimize" => Native.IsIconic(handle), "maximize" => Native.IsZoomed(handle), _ => !Native.IsIconic(handle) && !Native.IsZoomed(handle) };
		if (!done) throw new UserFacing("The window didn't change.");
		return new JsonObject { ["state"] = state };
	}
}
