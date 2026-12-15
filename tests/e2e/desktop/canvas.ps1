# A custom-drawn window for grounded visual tests: its "buttons" are painted pixels, invisible to UI Automation, the way
# games, canvases and some media apps draw their controls. A click lands only if it falls inside a painted button, and
# what was hit is written to -Log, so a test verifies the real effect instead of trusting a reply.
param([string]$Title = 'Yuna Canvas Test', [string]$Log = '')
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
function Note($text) { if ($Log) { Add-Content -LiteralPath $Log -Value $text -Encoding utf8 } }
$form = New-Object System.Windows.Forms.Form -Property @{ Text = $Title; Width = 760; Height = 460; StartPosition = 'CenterScreen'; BackColor = [System.Drawing.Color]::FromArgb(18, 18, 18) }
$canvas = New-Object System.Windows.Forms.Panel -Property @{ Dock = 'Fill'; AccessibleRole = 'Graphic'; AccessibleName = '' }
$buttons = @(
	@{ Name = 'Launch Rocket'; Rect = New-Object System.Drawing.Rectangle 60, 80, 260, 70 },
	@{ Name = 'Open Garden'; Rect = New-Object System.Drawing.Rectangle 400, 80, 260, 70 },
	@{ Name = 'Ring Bell'; Rect = New-Object System.Drawing.Rectangle 230, 220, 260, 70 }
)
$script:lit = ''
$font = New-Object System.Drawing.Font 'Segoe UI', 18
$canvas.Add_Paint({ param($s, $e)
	$e.Graphics.TextRenderingHint = 'ClearTypeGridFit'
	foreach ($b in $buttons) {
		$fill = if ($script:lit -eq $b.Name) { [System.Drawing.Color]::FromArgb(30, 215, 96) } else { [System.Drawing.Color]::FromArgb(60, 60, 60) }
		$e.Graphics.FillRectangle((New-Object System.Drawing.SolidBrush $fill), $b.Rect)
		$size = $e.Graphics.MeasureString($b.Name, $font)
		$e.Graphics.DrawString($b.Name, $font, [System.Drawing.Brushes]::White, $b.Rect.X + ($b.Rect.Width - $size.Width) / 2, $b.Rect.Y + ($b.Rect.Height - $size.Height) / 2)
	} })
$canvas.Add_MouseClick({ param($s, $e)
	$hit = $buttons | Where-Object { $_.Rect.Contains($e.Location) } | Select-Object -First 1
	if ($hit) { $script:lit = $hit.Name; Note "clicked|$($hit.Name)"; $canvas.Invalidate() } else { Note "missed|$($e.X),$($e.Y)" } })
$form.Controls.Add($canvas)
$form.Add_Shown({ Note 'shown'; $form.Activate() })
$form.Add_FormClosed({ Note 'closed' })
[void]$form.ShowDialog()
