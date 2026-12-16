param([Parameter(Mandatory)][string]$SourceFile, [Parameter(Mandatory)][string]$Destination)
$ErrorActionPreference = 'Stop'
$app = New-Object -ComObject PowerPoint.Application
$old = $app.AutomationSecurity
try {
    $app.AutomationSecurity = 3
    $deck = $app.Presentations.Open($SourceFile, -1, 0, 0)
    try {
        $scale = 1280 / [Math]::Max($deck.PageSetup.SlideWidth, $deck.PageSetup.SlideHeight)
        foreach ($slide in $deck.Slides) {
            $slide.Export((Join-Path $Destination "$($slide.SlideIndex).jpg"), 'JPG',
                [int]($scale * $deck.PageSetup.SlideWidth), [int]($scale * $deck.PageSetup.SlideHeight))
        }
    } finally { $deck.Close() }
} finally {
    $app.AutomationSecurity = $old
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app)
}
