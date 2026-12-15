# A throwaway Windows app for live tests: every common control, a "save changes?" prompt on close when -Dirty, and a
# log of what really happened (-Log), so tests verify effects in the app instead of trusting a success reply.
param([string]$Title = 'Yuna Test Form', [string]$Log = '', [switch]$Dirty)
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()
function Note($text) { if ($Log) { Add-Content -LiteralPath $Log -Value $text -Encoding utf8 } }
$form = New-Object System.Windows.Forms.Form -Property @{ Text = $Title; Width = 520; Height = 560; StartPosition = 'CenterScreen' }
$y = 16
function Row($label, $control, $name) {
	$l = New-Object System.Windows.Forms.Label -Property @{ Text = $label; Left = 16; Top = $script:y + 3; Width = 150; TabIndex = $script:y }
	$control.Left = 176; $control.Top = $script:y; $control.Name = $name; $control.AccessibleName = $label; $control.TabIndex = $script:y + 1
	if ($control.Width -lt 200) { $control.Width = 290 }
	$form.Controls.Add($l); $form.Controls.Add($control); $script:y += 36
}
$full = New-Object System.Windows.Forms.TextBox; Row 'Full name' $full 'full'
$mail = New-Object System.Windows.Forms.TextBox; Row 'Email address' $mail 'mail'
$phone = New-Object System.Windows.Forms.TextBox; Row 'Phone number' $phone 'phone'
$year = New-Object System.Windows.Forms.TextBox; Row 'Graduation year' $year 'year'
$program = New-Object System.Windows.Forms.ComboBox -Property @{ DropDownStyle = 'DropDownList' }
[void]$program.Items.AddRange(@('Computer Science', 'Business', 'Nursing')); Row 'Program' $program 'program'
$password = New-Object System.Windows.Forms.TextBox -Property @{ UseSystemPasswordChar = $true }; Row 'Password' $password 'password'
$group = New-Object System.Windows.Forms.GroupBox -Property @{ Text = 'Intake'; Left = 16; Top = $y; Width = 450; Height = 56 }
$spring = New-Object System.Windows.Forms.RadioButton -Property @{ Text = 'Spring'; Left = 160; Top = 20; Width = 100 }
$fall = New-Object System.Windows.Forms.RadioButton -Property @{ Text = 'Fall'; Left = 270; Top = 20; Width = 100 }
$group.Controls.AddRange(@($spring, $fall)); $form.Controls.Add($group); $y += 70
$news = New-Object System.Windows.Forms.CheckBox -Property @{ Text = 'Send me news'; Left = 176; Top = $y; Width = 200 }; $form.Controls.Add($news); $y += 34
$notes = New-Object System.Windows.Forms.TextBox -Property @{ Multiline = $true; Height = 70 }; Row 'Notes' $notes 'notes'; $y += 44
$go = New-Object System.Windows.Forms.Button -Property @{ Text = 'Continue'; Left = 176; Top = $y; Width = 120; Height = 30 }; $form.Controls.Add($go)
$status = New-Object System.Windows.Forms.Label -Property @{ Text = 'Not sent'; Left = 310; Top = $y + 7; Width = 160 }; $form.Controls.Add($status)
$go.Add_Click({ $status.Text = 'Saved'; Note ("continue|" + ($full.Text, $mail.Text, $phone.Text, $year.Text, $program.Text, $(if ($spring.Checked) { 'Spring' } elseif ($fall.Checked) { 'Fall' }), $news.Checked, $notes.Text, $password.Text.Length -join '|')) })
$form.Add_FormClosing({ param($s, $e)
	if ($Dirty) {
		$answer = [System.Windows.Forms.MessageBox]::Show($form, 'Save changes before closing?', $Title, 'YesNoCancel')
		Note "close-prompt|$answer"
		if ($answer -eq 'Cancel') { $e.Cancel = $true }
	} })
$form.Add_FormClosed({ Note 'closed' })
$form.Add_Shown({ Note 'shown' })
[void]$form.ShowDialog()
