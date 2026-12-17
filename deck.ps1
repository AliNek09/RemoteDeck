#requires -Version 7.4
$PSNativeCommandArgumentPassing = 'Standard'
$python = Get-Command python.exe -CommandType Application -TotalCount 1 -ErrorAction Stop
& $python.Source (Join-Path $PSScriptRoot 'deck') @args
exit $LASTEXITCODE
