// The universal control engine: what's in a window, and acting on it, through Windows UI Automation. It works on any
// app that exposes an accessible interface (native, Electron, and web pages in any browser) with no per-app code.
//
// ui.snapshot lists a window's controls and text once, in one cross-process call, and gives every element a short ref.
// ui.act does one thing to one ref, prefers the control's own accessibility action over the mouse, and then reads the
// control back: `verified` says what the control really holds, never what was intended.
// Password boxes are reported (so a form can be understood) but their content is never read, and only the credential
// broker (Credentials.cs) may write to one.
using System.Diagnostics;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using System.Windows.Automation;

namespace Yuna.WinHost;

static class Interface
{
	sealed record Item(AutomationElement Element, string Role, string Name, IntPtr Window);

	static readonly object Gate = new();
	static readonly Dictionary<string, List<Item>> Snapshots = [];
	static readonly Queue<string> Order = new();
	static int counter;

	static readonly Dictionary<ControlType, string> Roles = new()
	{
		[ControlType.Button] = "button", [ControlType.SplitButton] = "button", [ControlType.Edit] = "edit", [ControlType.ComboBox] = "combo_box",
		[ControlType.CheckBox] = "checkbox", [ControlType.RadioButton] = "radio", [ControlType.Hyperlink] = "link", [ControlType.ListItem] = "list_item",
		[ControlType.MenuItem] = "menu_item", [ControlType.TabItem] = "tab", [ControlType.TreeItem] = "tree_item", [ControlType.DataItem] = "row",
		[ControlType.Slider] = "slider", [ControlType.Spinner] = "spinner", [ControlType.Document] = "document", [ControlType.Text] = "text",
		[ControlType.Image] = "image", [ControlType.Header] = "header", [ControlType.HeaderItem] = "column", [ControlType.Window] = "dialog",
		[ControlType.Pane] = "pane", [ControlType.Group] = "group", [ControlType.Custom] = "custom",
	};
	static readonly HashSet<string> Fields = ["edit", "combo_box", "checkbox", "radio", "slider", "spinner"];
	// Containers: listed only when they hold the focus. Their contents are listed themselves.
	static readonly HashSet<string> Containers = ["pane", "group", "custom", "list", "toolbar", "statusbar", "titlebar", "menubar", "menu", "tree", "table", "datagrid", "thumb", "scrollbar", "separator", "header"];

	// Parts of a page worth knowing about, as browsers name them. They say where a control is, and what is an announcement.
	static readonly Dictionary<string, string> Places = new(StringComparer.OrdinalIgnoreCase)
	{
		["navigation"] = "navigation", ["banner"] = "banner", ["content information"] = "footer", ["complementary"] = "aside", ["dialog"] = "dialog", ["alert dialog"] = "dialog",
		["alert"] = "alert", ["status"] = "status", ["output"] = "status", ["search"] = "search", ["main"] = "main",
	};

	static CacheRequest Request()
	{
		var request = new CacheRequest { TreeScope = TreeScope.Subtree, TreeFilter = Automation.ControlViewCondition, AutomationElementMode = AutomationElementMode.Full };
		foreach (var property in new[]
		{
			AutomationElement.NameProperty, AutomationElement.ControlTypeProperty, AutomationElement.BoundingRectangleProperty, AutomationElement.IsEnabledProperty,
			AutomationElement.IsOffscreenProperty, AutomationElement.IsPasswordProperty, AutomationElement.HasKeyboardFocusProperty, AutomationElement.HelpTextProperty,
			AutomationElement.IsRequiredForFormProperty, AutomationElement.LocalizedControlTypeProperty,
			AutomationElement.IsValuePatternAvailableProperty, AutomationElement.IsTogglePatternAvailableProperty, AutomationElement.IsSelectionItemPatternAvailableProperty,
			AutomationElement.IsInvokePatternAvailableProperty, AutomationElement.IsTextPatternAvailableProperty,
			ValuePattern.ValueProperty, ValuePattern.IsReadOnlyProperty, TogglePattern.ToggleStateProperty, SelectionItemPattern.IsSelectedProperty,
		}) request.Add(property);
		return request;
	}

	static T Prop<T>(AutomationElement e, AutomationProperty property, T fallback)
	{
		try { return e.GetCachedPropertyValue(property, true) is T value ? value : fallback; } catch (InvalidOperationException) { return fallback; }
	}

	static string Squash(string? text, int max) => Windows.Clip(Regex.Replace(text ?? "", @"\s+", " ").Trim(), max);

	/// Runs UI Automation work with a limit: a hung app must never hang Yuna.
	static async Task<T> Bounded<T>(Func<T> work, double seconds)
	{
		try { return await Task.Run(work).WaitAsync(TimeSpan.FromSeconds(seconds)); }
		catch (TimeoutException) { throw new UserFacing("That app isn't answering, so I can't work its controls right now."); }
		catch (ElementNotAvailableException) { throw new UserFacing("That window changed or closed while I was working in it."); }
		catch (IndexOutOfRangeException) { throw new UserFacing("That window is asleep or still loading, so I can't read it yet."); } // .NET's answer to an empty tree from a suspended app
	}

	static IEnumerable<AutomationElement> Kids(AutomationElement element, Dictionary<AutomationElement, List<AutomationElement>> split) =>
		split.TryGetValue(element, out var found) ? found : element.CachedChildren.Cast<AutomationElement>();

	/// One read of the whole tree is fast, but .NET can't decode some apps' answer (WhatsApp, other WebView2 apps). Then
	/// each branch is read on its own, so only the part it can't decode is taken apart.
	static AutomationElement Load(AutomationElement element, Dictionary<AutomationElement, List<AutomationElement>> split, int depth)
	{
		try { return element.GetUpdatedCache(Request()); }
		catch (Exception e) when (e is IndexOutOfRangeException or ArgumentException or InvalidOperationException && depth < 60)
		{
			var request = Request();
			request.TreeScope = TreeScope.Element;
			AutomationElement self;
			var kids = new List<AutomationElement>();
			self = element.GetUpdatedCache(request);
			for (var child = TreeWalker.ControlViewWalker.GetFirstChild(element); child != null && kids.Count < 400; child = TreeWalker.ControlViewWalker.GetNextSibling(child))
			{
				try { kids.Add(Load(child, split, depth + 1)); }
				catch (Exception inner) when (inner is ElementNotAvailableException or IndexOutOfRangeException or ArgumentException or InvalidOperationException) { }
			}
			split[self] = kids;
			return self;
		}
	}

	public static async Task<JsonNode?> Snapshot(JsonObject a)
	{
		var hwnd = a.Long("hwnd") != 0 ? new IntPtr(a.Long("hwnd")) : Native.GetForegroundWindow();
		if (hwnd == IntPtr.Zero || !Native.IsWindow(hwnd)) throw new UserFacing("That window isn't open any more.");
		var max = Math.Clamp((int)a.Num("max", 600), 10, 1500);
		if (Embedded.Suits(hwnd)) return await Bounded(() => Embedded.Snapshot(hwnd, max), 15);
		var watch = Stopwatch.StartNew();
		// A browser builds its page tree only once someone asks, and fills it in over the next second: wait for the page
		// itself, not for a fixed time.
		var fresh = Ui.EnableWebAccessibility(hwnd);
		var items = new List<Item>();
		var rows = new JsonArray();
		string url = "", pageTitle = "", lastText = "";
		var split = new Dictionary<AutomationElement, List<AutomationElement>>(ReferenceEqualityComparer.Instance);
		var truncated = false;
		var id = $"s{Interlocked.Increment(ref counter)}";

		void Walk(AutomationElement element, string group, bool page, int depth, string place, bool heading)
		{
			if (depth > 90) return;
			foreach (var child in Kids(element, split))
			{
				if (items.Count >= max) { truncated = true; return; }
				var type = Prop(child, AutomationElement.ControlTypeProperty, ControlType.Custom);
				var role = Roles.TryGetValue(type, out var known) ? known : type.ProgrammaticName.Replace("ControlType.", "").ToLowerInvariant();
				var name = Squash(Secret.Hide(Prop(child, AutomationElement.NameProperty, "")), 200);
				var starred = Fields.Contains(role) && name.EndsWith('*'); // "Email *": the star means required
				if (starred) name = name.TrimEnd('*', ' ');
				var hasValue = Prop(child, AutomationElement.IsValuePatternAvailableProperty, false);
				var readOnly = Prop(child, ValuePattern.IsReadOnlyProperty, true);
				var password = Prop(child, AutomationElement.IsPasswordProperty, false);
				if (password || hasValue && type == ControlType.Edit) password = Secret.Is(child, password); // stays secret behind a "show password" button
				var value = hasValue && !password ? Secret.Hide(Prop(child, ValuePattern.ValueProperty, "")) ?? "" : "";
				var inPage = page;
				var localized = page ? Prop(child, AutomationElement.LocalizedControlTypeProperty, "") : "";
				var where = Places.TryGetValue(localized, out var named) ? named : type == ControlType.Window ? "dialog" : place;
				var isHeading = heading || localized.Equals("heading", StringComparison.OrdinalIgnoreCase);
				var rich = false;
				if (role == "document" && Regex.IsMatch(value, "^(https?|file):", RegexOptions.IgnoreCase))
				{
					if (url.Length == 0) { url = value; pageTitle = name; }
					inPage = true;
				}
				// A rich editor (contenteditable, Word, Notepad, a multi-line box) is a document or group with a writable value,
				// or a document outside any web page that only offers text.
				else if ((role is "document" or "group" or "custom" or "pane") && (hasValue ? !readOnly : role == "document" && !page && Prop(child, AutomationElement.IsTextPatternAvailableProperty, false))) { role = "edit"; rich = true; }
				// A web date or time box is one field made of small month/day/year spinners.
				var parts = role == "edit" ? DateParts(Kids(child, split).SelectMany(c => Kids(c, split).Prepend(c)), cached: true) : [];
				var rect = Prop(child, AutomationElement.BoundingRectangleProperty, System.Windows.Rect.Empty);
				var focused = Prop(child, AutomationElement.HasKeyboardFocusProperty, false);
				var isField = Fields.Contains(role);
				var toggles = Prop(child, AutomationElement.IsTogglePatternAvailableProperty, false);
				var selects = Prop(child, AutomationElement.IsSelectionItemPatternAvailableProperty, false);
				var keep = !rect.IsEmpty && rect.Width > 0 && rect.Height > 0 && role != "document"
					&& (isField || focused || name.Length > 0 && !Containers.Contains(role)
						|| name.Length > 0 && role is "group" or "custom" && Prop(child, AutomationElement.IsInvokePatternAvailableProperty, false));
				if (role == "text" && name == lastText) keep = false; // a link's or button's own caption, said once already
				if (keep)
				{
					items.Add(new Item(child, role, name, hwnd));
					var row = new JsonObject { ["ref"] = $"{id}.{items.Count}", ["role"] = role, ["name"] = name, ["x"] = (int)rect.X, ["y"] = (int)rect.Y, ["w"] = (int)rect.Width, ["h"] = (int)rect.Height };
					if (inPage) row["page"] = true;
					if (where.Length > 0 && where != "main") row["in"] = where;
					if (isHeading) row["heading"] = true;
					if (rich) row["rich"] = true;
					if (role == "link" && value.StartsWith("http", StringComparison.OrdinalIgnoreCase)) row["url"] = value;
					if (group.Length > 0 && isField) row["group"] = group;
					if (focused) row["focused"] = true;
					if (!Prop(child, AutomationElement.IsEnabledProperty, true)) row["disabled"] = true;
					if (Prop(child, AutomationElement.IsOffscreenProperty, false)) row["offscreen"] = true;
					if (isField)
					{
						if (password) row["password"] = true;
						else if (parts.Count > 0) row["value"] = DateValue(parts, cached: true);
						else if (hasValue) row["value"] = Squash(value, 300);
						if (role is "edit" or "spinner" && hasValue && readOnly && parts.Count == 0) row["readonly"] = true;
						if (parts.Count > 0) row["kind"] = parts.ContainsKey("yyyy") ? parts.ContainsKey("hh") ? "datetime" : "date" : "time";
						if (starred || Prop(child, AutomationElement.IsRequiredForFormProperty, false)) row["required"] = true;
						var help = Squash(Prop(child, AutomationElement.HelpTextProperty, ""), 120);
						if (help.Length > 0) row["help"] = help;
					}
					if (toggles) row["checked"] = Prop(child, TogglePattern.ToggleStateProperty, ToggleState.Off) == ToggleState.On;
					else if (selects) row["checked"] = Prop(child, SelectionItemPattern.IsSelectedProperty, false);
					rows.Add(row);
				}
				if (name.Length > 0) lastText = name;
				if (role is "combo_box" or "slider" or "spinner" || parts.Count > 0) continue; // its options and arrow buttons are parts of it
				Walk(child, type == ControlType.Group && name.Length > 0 ? name : group, inPage, depth + 1, where, isHeading);
			}
		}
		var woken = fresh;
		for (var attempt = 0; ; attempt++)
		{
			var root = await Bounded(() => Load(AutomationElement.FromHandle(hwnd), split, 0), 12);
			items.Clear(); rows.Clear(); url = pageTitle = lastText = ""; truncated = false;
			await Bounded(() => { Walk(root, "", false, 0, "", false); return 0; }, 10);
			// A web app showing next to nothing has gone deaf to the first wake-up: ask it again.
			if (!woken && rows.Count < 15 && Ui.IsWebWindow(hwnd))
			{
				Ui.ForgetWebAccessibility(hwnd);
				woken = fresh = Ui.EnableWebAccessibility(hwnd);
			}
			if (!fresh || attempt >= 10 || rows.Count >= 15 && rows.Any(r => r!["page"] != null || Ui.IsWebWindow(hwnd))) break;
			await Task.Delay(200);
		}
		NameFromNearbyText(rows);
		lock (Gate)
		{
			Snapshots[id] = items;
			Order.Enqueue(id);
			while (Order.Count > 6) Snapshots.Remove(Order.Dequeue());
		}
		var result = new JsonObject { ["snapshot"] = id, ["window"] = Windows.Describe(hwnd), ["elements"] = rows, ["truncated"] = truncated, ["ms"] = watch.ElapsedMilliseconds };
		if (url.Length > 0) { result["url"] = url; result["page_title"] = pageTitle; }
		return result;
	}

	/// A field whose app gave it no accessible name is named after the text just left of it or just above it.
	static void NameFromNearbyText(JsonArray rows)
	{
		static int N(JsonObject r, string key) => r[key]!.GetValue<int>();
		static string S(JsonObject r, string key) => r[key]!.GetValue<string>();
		var all = rows.Select(r => r!.AsObject()).ToList();
		var texts = all.Where(r => S(r, "role") == "text").ToList();
		foreach (var row in all.Where(r => Fields.Contains(S(r, "role")) && S(r, "name").Length == 0))
		{
			int x = N(row, "x"), y = N(row, "y"), middle = y + Math.Min(N(row, "h"), 40) / 2;
			var best = texts.Select(t =>
			{
				int right = N(t, "x") + N(t, "w"), bottom = N(t, "y") + N(t, "h");
				var left = right <= x + 8 && Math.Abs(N(t, "y") + N(t, "h") / 2 - middle) < 18 ? x - right : int.MaxValue;
				var above = bottom <= y + 4 && Math.Abs(N(t, "x") - x) < 60 ? (y - bottom) * 2 : int.MaxValue;
				return (distance: Math.Min(left, above), name: S(t, "name"));
			}).Where(t => t.distance < 260).OrderBy(t => t.distance).FirstOrDefault();
			if (!string.IsNullOrEmpty(best.name)) { row["name"] = best.name.TrimEnd(':', ' ', '*'); row["named_by"] = "nearby text"; }
		}
	}

	public static IntPtr WindowOf(string reference) => Resolve(reference).Window;

	static Item Resolve(string reference)
	{
		var parts = reference.Split('.');
		lock (Gate)
		{
			if (parts.Length == 2 && Snapshots.TryGetValue(parts[0], out var items) && int.TryParse(parts[1], out var index) && index >= 1 && index <= items.Count)
				return items[index - 1];
		}
		throw new UserFacing("The screen changed since I last looked. Ask me again.");
	}

	static bool Has<T>(AutomationElement e, AutomationPattern pattern, out T value) where T : class
	{
		value = null!;
		try { if (e.TryGetCurrentPattern(pattern, out var found)) { value = (T)found; return true; } } catch (InvalidOperationException) { }
		return false;
	}

	static string? ReadValue(AutomationElement e)
	{
		try
		{
			if (Secret.Is(e, e.Current.IsPassword)) return null;
			if (Has<ValuePattern>(e, ValuePattern.Pattern, out var value)) return Secret.Hide(value.Current.Value) ?? "";
			if (Has<TextPattern>(e, TextPattern.Pattern, out var text)) return Secret.Hide(text.DocumentRange.GetText(20_000));
		}
		catch (InvalidOperationException) { }
		return null;
	}

	static string Comparable(string? text) => Regex.Replace(text ?? "", @"\s+", " ").Trim();

	static void Reveal(AutomationElement e)
	{
		try { if (Has<ScrollItemPattern>(e, ScrollItemPattern.Pattern, out var scroll)) scroll.ScrollIntoView(); } catch (InvalidOperationException) { }
	}

	/// A real click, for controls with no accessibility action. Only after checking that the window is in front and that
	/// the point really belongs to that window, so a click can't land on something covering it.
	static void RealClick(Item item)
	{
		Reveal(item.Element);
		if (!Windows.ForceForeground(item.Window)) throw new UserFacing("Windows wouldn't bring that window to the front, so I didn't click.");
		Thread.Sleep(60);
		var rect = item.Element.Current.BoundingRectangle;
		if (rect.IsEmpty || rect.Width < 1) throw new UserFacing("That control isn't showing, so I can't click it.");
		int x = (int)(rect.X + rect.Width / 2), y = (int)(rect.Y + rect.Height / 2);
		if (!Pointer.Belongs(x, y, item.Window)) throw new UserFacing("Something is covering that control, so I didn't click.");
		Pointer.Click(x, y);
	}

	static void TypeOver(Item item, string value)
	{
		if (!Windows.ForceForeground(item.Window)) throw new UserFacing("Windows wouldn't bring that window to the front, so I didn't type.");
		try { item.Element.SetFocus(); } catch (InvalidOperationException) { RealClick(item); }
		Thread.Sleep(80);
		if (!FocusIs(item.Element)) throw new UserFacing("I couldn't put the cursor in that box, so I didn't type.");
		Keys.Chord("select_all", 0);
		Thread.Sleep(40);
		if (value.Length == 0) Keys.Chord("delete", 0); else Typist.Characters(value, item.Window);
		Thread.Sleep(120);
	}

	static bool FocusIs(AutomationElement e)
	{
		try
		{
			for (var f = AutomationElement.FocusedElement; f != null; f = TreeWalker.ControlViewWalker.GetParent(f))
				if (Automation.Compare(f, e)) return true;
		}
		catch (InvalidOperationException) { }
		return false;
	}

	public static Task<JsonNode?> Act(JsonObject a)
	{
		if (Embedded.Owns(a.Str("ref"))) return Bounded(() => (JsonNode?)Embedded.Act(a), 20);
		var item = Resolve(a.Str("ref"));
		var action = a.Str("action");
		var value = a.Str("value");
		return Bounded<JsonNode?>(() =>
		{
			var e = item.Element;
			if (action is not ("read" or "options" or "focus")) Launcher.Refuse(item.Window);
			if (action != "read" && !e.Current.IsEnabled) throw new UserFacing($"“{item.Name}” is greyed out right now.");
			return action switch
			{
				"click" => Click(item),
				"set" => Set(item, value),
				"check" or "uncheck" => Check(item, action == "check"),
				"select" => Select(item, value),
				"options" => new JsonObject { ["options"] = OptionNames(item) },
				"focus" => Focus(item),
				"read" => new JsonObject { ["value"] = DatePartsOf(e) is { Count: > 0 } date ? DateValue(date, cached: false) : ReadValue(e), ["checked"] = Checked(e) },
				_ => throw new UserFacing("I don't know that action."),
			};
		}, 15);
	}

	static JsonNode Click(Item item)
	{
		var e = item.Element;
		var method = "accessibility";
		if (item.Role == "edit") return Focus(item);
		if (Has<InvokePattern>(e, InvokePattern.Pattern, out var invoke))
		{
			// Invoke can block while the app shows a dialog of its own; that still counts as pressed.
			var pressed = Task.Run(invoke.Invoke);
			try { pressed.Wait(2500); } catch (AggregateException) { RealClick(item); method = "mouse"; }
		}
		else if (Has<SelectionItemPattern>(e, SelectionItemPattern.Pattern, out var select)) select.Select();
		else if (Has<TogglePattern>(e, TogglePattern.Pattern, out var toggle)) toggle.Toggle();
		else if (Has<ExpandCollapsePattern>(e, ExpandCollapsePattern.Pattern, out var expand))
		{
			if (expand.Current.ExpandCollapseState == ExpandCollapseState.Expanded) expand.Collapse(); else expand.Expand();
		}
		else { RealClick(item); method = "mouse"; }
		return new JsonObject { ["done"] = true, ["method"] = method, ["name"] = item.Name };
	}

	static JsonNode Focus(Item item)
	{
		Windows.ForceForeground(item.Window);
		Reveal(item.Element);
		try { item.Element.SetFocus(); } catch (InvalidOperationException) { RealClick(item); }
		Thread.Sleep(80);
		return new JsonObject { ["done"] = true, ["verified"] = FocusIs(item.Element), ["name"] = item.Name };
	}

	/// The month/day/year (hour/minute) boxes inside a web date or time box, by the part each one holds.
	static Dictionary<string, AutomationElement> DateParts(IEnumerable<AutomationElement> candidates, bool cached)
	{
		var parts = new Dictionary<string, AutomationElement>();
		foreach (var c in candidates)
		{
			var type = cached ? Prop(c, AutomationElement.ControlTypeProperty, ControlType.Custom) : c.Current.ControlType;
			if (type != ControlType.Spinner) continue;
			var name = (cached ? Prop(c, AutomationElement.NameProperty, "") : c.Current.Name).ToLowerInvariant();
			var part = name.StartsWith("month") ? "mm" : name.StartsWith("day") ? "dd" : name.StartsWith("year") ? "yyyy" : name.StartsWith("hour") ? "hh" : name.StartsWith("minute") ? "mi" : name.StartsWith("am/pm") ? "ap" : "";
			if (part.Length > 0) parts[part] = c;
		}
		return parts.Count >= 2 ? parts : [];
	}

	static Dictionary<string, AutomationElement> DatePartsOf(AutomationElement e) =>
		DateParts(e.FindAll(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Spinner)).Cast<AutomationElement>(), cached: false);

	/// What a web date box holds now, from its parts ("" until every part is filled): the box itself reports nothing.
	static string DateValue(Dictionary<string, AutomationElement> parts, bool cached)
	{
		int Part(string key)
		{
			if (!parts.TryGetValue(key, out var box)) return -1;
			try
			{
				var text = cached ? Prop(box, ValuePattern.ValueProperty, "") : Has<ValuePattern>(box, ValuePattern.Pattern, out var value) ? value.Current.Value : "";
				return int.TryParse(text, out var number) ? number : -1;
			}
			catch (InvalidOperationException) { return -1; }
		}
		int year = Part("yyyy"), month = Part("mm"), day = Part("dd"), hour = Part("hh"), minute = Part("mi");
		if (parts.ContainsKey("yyyy") && (year <= 0 || month <= 0 || day <= 0)) return "";
		var date = parts.ContainsKey("yyyy") ? $"{year:0000}-{month:00}-{day:00}" : "";
		if (hour < 0 || minute < 0) return date;
		if (parts.TryGetValue("ap", out var half))
		{
			string text;
			try { text = cached ? Prop(half, ValuePattern.ValueProperty, "") : Has<ValuePattern>(half, ValuePattern.Pattern, out var value) ? value.Current.Value : ""; } catch (InvalidOperationException) { text = ""; }
			hour = hour % 12 + (text.StartsWith("p", StringComparison.OrdinalIgnoreCase) || text == "2" ? 12 : 0);
		}
		return $"{date}{(date.Length > 0 ? "T" : "")}{hour:00}:{minute:00}";
	}

	/// value: 2001-05-14, 14:30 or 2001-05-14T14:30. Each part is typed into its own box, whatever order the region uses.
	static JsonNode SetDate(Item item, Dictionary<string, AutomationElement> parts, string value)
	{
		var m = Regex.Match(value.Trim(), @"^(?:(\d{4})-(\d{2})-(\d{2}))?[T ]?(?:(\d{2}):(\d{2}))?$");
		if (!m.Success || value.Trim().Length == 0) throw new UserFacing($"“{item.Name}” needs a full date, with the day, month and year.");
		if (!Windows.ForceForeground(item.Window)) throw new UserFacing("Windows wouldn't bring that window to the front, so I didn't type.");
		var hour = m.Groups[4].Success ? int.Parse(m.Groups[4].Value) : 0;
		var wanted = new Dictionary<string, string> { ["mm"] = m.Groups[2].Value, ["dd"] = m.Groups[3].Value, ["yyyy"] = m.Groups[1].Value, ["mi"] = m.Groups[5].Value };
		if (m.Groups[4].Success) wanted["hh"] = parts.ContainsKey("ap") ? (hour % 12 == 0 ? 12 : hour % 12).ToString("00") : hour.ToString("00");
		if (m.Groups[4].Success) wanted["ap"] = hour >= 12 ? "p" : "a";
		foreach (var part in new[] { "yyyy", "mm", "dd", "hh", "mi", "ap" }) // the year first, so 29 February is never refused
		{
			if (!parts.TryGetValue(part, out var box) || !wanted.TryGetValue(part, out var digits) || digits.Length == 0) continue;
			box.SetFocus();
			Thread.Sleep(50);
			if (!FocusIs(box)) throw new UserFacing($"I couldn't put the cursor in “{item.Name}”, so I didn't type.");
			Typist.Characters(digits, item.Window);
			Thread.Sleep(50);
		}
		Thread.Sleep(80);
		var now = DateValue(parts, cached: false);
		return new JsonObject { ["done"] = true, ["method"] = "keyboard", ["value"] = now, ["verified"] = now == value.Trim().Replace(' ', 'T') };
	}

	static JsonNode Set(Item item, string value)
	{
		var e = item.Element;
		if (Secret.Is(e, e.Current.IsPassword)) throw new UserFacing("That's a password box. I only fill those from your saved sign-ins.");
		var dateParts = DatePartsOf(e);
		if (dateParts.Count > 0) return SetDate(item, dateParts, value);
		var hasValue = Has<ValuePattern>(e, ValuePattern.Pattern, out var pattern);
		var writable = hasValue && !pattern.Current.IsReadOnly;
		if (item.Role == "combo_box" && !writable) return Select(item, value);
		if (hasValue && !writable) throw new UserFacing($"“{item.Name}” can't be changed.");
		var method = "accessibility";
		if (writable)
		{
			try { pattern.SetValue(value); } catch (Exception error) when (error is InvalidOperationException or ArgumentException) { }
			Thread.Sleep(80);
		}
		if (Comparable(ReadValue(e)) != Comparable(value))
		{
			TypeOver(item, value); // rich editors and masked boxes ignore a set value: type it like a person would
			method = "keyboard";
		}
		var now = ReadValue(e);
		return new JsonObject { ["done"] = true, ["method"] = method, ["value"] = Squash(now, 400), ["verified"] = Comparable(now) == Comparable(value) };
	}

	static bool? Checked(AutomationElement e) =>
		Has<TogglePattern>(e, TogglePattern.Pattern, out var toggle) ? toggle.Current.ToggleState == ToggleState.On
		: Has<SelectionItemPattern>(e, SelectionItemPattern.Pattern, out var select) ? select.Current.IsSelected : null;

	static JsonNode Check(Item item, bool on)
	{
		var e = item.Element;
		if (Checked(e) != on)
		{
			if (Has<TogglePattern>(e, TogglePattern.Pattern, out var toggle)) toggle.Toggle();
			else if (on && Has<SelectionItemPattern>(e, SelectionItemPattern.Pattern, out var select)) select.Select();
			else RealClick(item);
			Thread.Sleep(80);
			if (Checked(e) is bool state && state != on) { RealClick(item); Thread.Sleep(120); } // some web controls only answer a click
		}
		return new JsonObject { ["done"] = true, ["checked"] = Checked(e), ["verified"] = Checked(e) == on };
	}

	static List<(AutomationElement element, string name)> Options(Item item)
	{
		var e = item.Element;
		var choices = new OrCondition(new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem), new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.MenuItem));
		List<(AutomationElement, string)> Read()
		{
			var found = new List<(AutomationElement, string)>();
			foreach (AutomationElement option in e.FindAll(TreeScope.Descendants, choices))
			{
				try { var name = Squash(option.Current.Name, 160); if (name.Length > 0) found.Add((option, name)); } catch (ElementNotAvailableException) { }
				if (found.Count >= 300) break;
			}
			return found;
		}
		var options = Read();
		if (options.Count == 0 && Has<ExpandCollapsePattern>(e, ExpandCollapsePattern.Pattern, out var expand))
		{
			expand.Expand(); // many lists only exist while open
			for (var i = 0; i < 12 && options.Count == 0; i++) { Thread.Sleep(80); options = Read(); }
		}
		return options;
	}

	static JsonArray OptionNames(Item item)
	{
		var names = new JsonArray([.. Options(item).Take(60).Select(o => (JsonNode)o.name)]);
		Collapse(item.Element);
		return names;
	}

	static JsonNode Select(Item item, string wanted)
	{
		var e = item.Element;
		var options = Options(item);
		var goal = wanted.Trim();
		var match = options.FirstOrDefault(o => o.name.Equals(goal, StringComparison.OrdinalIgnoreCase));
		if (match.element == null && goal.Length > 0)
		{
			var close = options.Where(o => o.name.Contains(goal, StringComparison.OrdinalIgnoreCase)).ToList();
			if (close.Count == 1) match = close[0];
		}
		if (match.element == null)
		{
			Collapse(e);
			return new JsonObject { ["done"] = false, ["verified"] = false, ["options"] = new JsonArray([.. options.Take(40).Select(o => (JsonNode)o.name)]) };
		}
		if (Has<SelectionItemPattern>(match.element, SelectionItemPattern.Pattern, out var select)) select.Select();
		else if (Has<InvokePattern>(match.element, InvokePattern.Pattern, out var invoke)) invoke.Invoke();
		Thread.Sleep(80);
		Collapse(e);
		Thread.Sleep(60);
		var now = ReadValue(e);
		if (string.IsNullOrEmpty(now) && Has<SelectionPattern>(e, SelectionPattern.Pattern, out var selection))
			try { now = selection.Current.GetSelection().FirstOrDefault()?.Current.Name; } catch (InvalidOperationException) { }
		return new JsonObject { ["done"] = true, ["value"] = now, ["verified"] = Comparable(now).Equals(Comparable(match.name), StringComparison.OrdinalIgnoreCase) };
	}

	static void Collapse(AutomationElement e)
	{
		try { if (Has<ExpandCollapsePattern>(e, ExpandCollapsePattern.Pattern, out var x) && x.Current.ExpandCollapseState == ExpandCollapseState.Expanded) x.Collapse(); } catch (InvalidOperationException) { }
	}

	// ---------------------------------------------------------------- for the credential broker only

	/// The password box behind a ref, and the address of every page around it, innermost first (none for a desktop app).
	/// A page can fake a document inside itself but never the real one around it, so the caller must accept all of them.
	public static (AutomationElement box, List<string> pages, IntPtr window) PasswordBox(string reference)
	{
		var item = Resolve(reference);
		if (!item.Element.Current.IsPassword) throw new UserFacing("That isn't a password box.");
		var pages = new List<string>();
		for (var p = TreeWalker.ControlViewWalker.GetParent(item.Element); p != null; p = TreeWalker.ControlViewWalker.GetParent(p))
			if (p.Current.ControlType == ControlType.Document) 
			{
				// Only a real page root states an address; an element inside a page that calls itself a document doesn't count.
				var root = p.Current.AutomationId == "RootWebArea" || p.Current.FrameworkId == "Gecko";
				pages.Add(root && Has<ValuePattern>(p, ValuePattern.Pattern, out var value) ? value.Current.Value ?? "" : "");
			}
		return (item.Element, pages, item.Window);
	}

	public static void WritePassword(AutomationElement box, IntPtr window, string secret)
	{
		Secret.Filled(box, secret); // before it is written, so it is never readable
		if (Has<ValuePattern>(box, ValuePattern.Pattern, out var pattern) && !pattern.Current.IsReadOnly) { pattern.SetValue(secret); return; }
		if (!Windows.ForceForeground(window)) throw new UserFacing("Windows wouldn't bring that window to the front, so I didn't sign in.");
		box.SetFocus();
		Thread.Sleep(80);
		if (!FocusIs(box)) throw new UserFacing("I couldn't put the cursor in the password box, so I didn't sign in.");
		Keys.Chord("select_all", 0);
		Typist.Characters(secret, window);
	}
}
