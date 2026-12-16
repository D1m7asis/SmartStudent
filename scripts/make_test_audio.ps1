# Run with Windows PowerShell (System.Speech). This is synthetic QA audio, not a lecture.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voice = $speaker.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq 'ru-RU' } | Select-Object -First 1
if (-not $voice) { throw 'A Russian Windows speech voice is required for this optional test' }
$speaker.SelectVoice($voice.VoiceInfo.Name)
$speaker.Rate = -1
$path = Join-Path (Split-Path $PSScriptRoot -Parent) 'runtime\questions.wav'
$speaker.SetOutputToWaveFile($path)
$builder = New-Object System.Speech.Synthesis.PromptBuilder -ArgumentList ([System.Globalization.CultureInfo]::GetCultureInfo('ru-RU'))
$builder.AppendText('Сегодня мы изучаем реляционные базы данных. В таблицах хранятся строки и столбцы.')
$builder.AppendBreak([TimeSpan]::FromSeconds(2))
$builder.AppendText('Чем первичный ключ отличается от внешнего ключа?')
$builder.AppendBreak([TimeSpan]::FromSeconds(8))
$builder.AppendText('Что означает атомарность транзакции?')
$builder.AppendBreak([TimeSpan]::FromSeconds(8))
$speaker.Speak($builder)
$speaker.Dispose()
Write-Output 'Synthetic Russian QA audio created'
