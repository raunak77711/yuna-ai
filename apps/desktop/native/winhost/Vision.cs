// Seeing a window the way the owner sees it, with the geometry needed to act on what is seen.
//
// screen.grab returns one window as a PNG together with exactly where it is on screen: the rectangle in physical
// pixels (this helper is per-monitor DPI aware, so the same space as SetCursorPos, UI Automation and OCR), the
// window's DPI, the scale the picture was reduced by, and a tiny grey thumbprint for cheap before/after comparisons.
// A point in the picture maps to the screen as rect.x + px / scale, rect.y + py / scale on any monitor and at any
// Windows scaling. Nothing is saved; the picture goes only to whoever asked (the agent, then the owner's vision model).
//
// Yuna's own windows are content-protected, so they never appear in these pictures.
using System.IO;
using System.Runtime.InteropServices;
using System.Text.Json.Nodes;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace Yuna.WinHost;

static class Vision
{
	[StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
	[StructLayout(LayoutKind.Sequential)] struct POINT { public int X, Y; }
	[DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(IntPtr hwnd, int attribute, out RECT value, int size);
	[DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr hwnd, out RECT rect);
	[DllImport("user32.dll")] static extern uint GetDpiForWindow(IntPtr hwnd);
	[DllImport("user32.dll")] static extern IntPtr WindowFromPoint(POINT point);
	[DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);
	const int DWMWA_EXTENDED_FRAME_BOUNDS = 9;
	public const int ThumbWidth = 32, ThumbHeight = 18;

	/// The window's visible rectangle (without the invisible resize border Windows 10/11 adds), in physical pixels.
	public static RECT Bounds(IntPtr hwnd)
	{
		if (DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, out var r, Marshal.SizeOf<RECT>()) != 0) GetWindowRect(hwnd, out r);
		return r;
	}

	static IntPtr Resolve(JsonObject a)
	{
		var hwnd = a.Long("hwnd") != 0 ? new IntPtr(a.Long("hwnd")) : Native.GetForegroundWindow();
		if (hwnd == IntPtr.Zero || !Native.IsWindow(hwnd)) throw new UserFacing("That window isn't open any more.");
		if (Native.IsIconic(hwnd) || !Native.IsWindowVisible(hwnd)) throw new UserFacing("That window is minimised, so there's nothing to see.");
		return hwnd;
	}

	/// Whether other programs' windows cover parts of this one: sampled on a 6 x 6 grid inside it.
	static bool Covered(IntPtr hwnd, RECT r)
	{
		var pid = Native.Owner(hwnd).pid;
		for (var i = 1; i <= 6; i++)
			for (var j = 1; j <= 6; j++)
			{
				var point = new POINT { X = r.Left + (r.Right - r.Left) * i / 7, Y = r.Top + (r.Bottom - r.Top) * j / 7 };
				var at = GetAncestor(WindowFromPoint(point), 2);
				if (at != hwnd && at != IntPtr.Zero && Native.Owner(at).pid != pid) return true;
			}
		return false;
	}

	/// 32 x 18 grey levels, one byte each: enough to tell whether a window changed after an action, without a model.
	public static byte[] Thumb(byte[] bgra, int w, int h)
	{
		var thumb = new byte[ThumbWidth * ThumbHeight];
		for (var ty = 0; ty < ThumbHeight; ty++)
			for (var tx = 0; tx < ThumbWidth; tx++)
			{
				int x0 = tx * w / ThumbWidth, x1 = Math.Max(x0 + 1, (tx + 1) * w / ThumbWidth);
				int y0 = ty * h / ThumbHeight, y1 = Math.Max(y0 + 1, (ty + 1) * h / ThumbHeight);
				long sum = 0, count = 0;
				var stepX = Math.Max(1, (x1 - x0) / 6);
				var stepY = Math.Max(1, (y1 - y0) / 6);
				for (var y = y0; y < y1 && y < h; y += stepY)
					for (var x = x0; x < x1 && x < w; x += stepX)
					{
						var i = (y * w + x) * 4;
						sum += (bgra[i] * 29 + bgra[i + 1] * 150 + bgra[i + 2] * 77) >> 8;
						count++;
					}
				thumb[ty * ThumbWidth + tx] = (byte)(count == 0 ? 0 : sum / count);
			}
		return thumb;
	}

	static string Png(byte[] bgra, int w, int h, double scale)
	{
		BitmapSource bitmap = BitmapSource.Create(w, h, 96, 96, PixelFormats.Bgra32, null, bgra, w * 4);
		if (scale < 0.999) bitmap = new TransformedBitmap(bitmap, new ScaleTransform(scale, scale));
		var encoder = new PngBitmapEncoder();
		encoder.Frames.Add(BitmapFrame.Create(bitmap));
		using var stream = new MemoryStream();
		encoder.Save(stream);
		return Convert.ToBase64String(stream.ToArray());
	}

	/// screen.grab {hwnd?, max_side?, picture?}: the window as seen now, and where it is. picture=false returns only the
	/// geometry and the thumbprint (for checking whether an action changed anything).
	public static JsonNode Grab(JsonObject a)
	{
		var hwnd = Resolve(a);
		Launcher.Refuse(hwnd); // a Run box or terminal is never looked at for acting on
		var r = Bounds(hwnd);
		int w = Math.Clamp(r.Right - r.Left, 1, 8000), h = Math.Clamp(r.Bottom - r.Top, 1, 8000);
		var bgra = Ocr.Capture(r.Left, r.Top, w, h);
		var maxSide = Math.Clamp((int)a.Num("max_side", 1568), 256, 3072);
		var scale = Math.Min(1.0, maxSide / (double)Math.Max(w, h));
		var (pid, process) = Native.Owner(hwnd);
		var result = new JsonObject
		{
			["hwnd"] = hwnd.ToInt64(),
			["pid"] = pid,
			["process"] = process,
			["title"] = Native.Title(hwnd),
			["rect"] = new JsonObject { ["x"] = r.Left, ["y"] = r.Top, ["w"] = w, ["h"] = h },
			["dpi"] = (int)GetDpiForWindow(hwnd),
			["scale"] = Math.Round(scale, 6),
			["width"] = (int)Math.Round(w * scale),
			["height"] = (int)Math.Round(h * scale),
			["foreground"] = Native.GetForegroundWindow() == hwnd,
			["covered"] = Covered(hwnd, r),
			["thumb"] = Convert.ToBase64String(Thumb(bgra, w, h)),
		};
		if (a["picture"]?.GetValueKind() != System.Text.Json.JsonValueKind.False) result["png_b64"] = Png(bgra, w, h, scale);
		return result;
	}

	/// The checks a grounded pointer action must pass, against what was true when the picture was taken. Throws with a
	/// reason the owner can hear; returns nothing when it is still safe to act at (x, y).
	public static void Guard(JsonObject a, int x, int y)
	{
		var expected = a.Long("expect_hwnd");
		if (expected == 0) return;
		var hwnd = new IntPtr(expected);
		if (!Native.IsWindow(hwnd) || Native.IsIconic(hwnd)) throw new UserFacing("That window closed or was minimised since I looked, so I didn't click.");
		if (a["expect_rect"] is JsonObject want)
		{
			var r = Bounds(hwnd);
			var drift = Math.Max(Math.Max(Math.Abs(r.Left - want.Num("x")), Math.Abs(r.Top - want.Num("y"))),
				Math.Max(Math.Abs(r.Right - r.Left - want.Num("w")), Math.Abs(r.Bottom - r.Top - want.Num("h"))));
			if (drift > 4) throw new UserFacing("That window moved or changed size since I looked, so I didn't click.");
			if (x < r.Left || y < r.Top || x >= r.Right || y >= r.Bottom) throw new UserFacing("That spot is outside the window, so I didn't click.");
		}
		if (a.Bool("require_foreground") && GetAncestor(Native.GetForegroundWindow(), 2) != hwnd)
			throw new UserFacing("That window isn't in front any more, so I didn't click.");
		if (!Pointer.Belongs(x, y, hwnd)) throw new UserFacing("Something else is in the way at that spot, so I didn't click.");
	}
}
