# Keep the model profile local to this command. Other skill installations keep their own config.
$profilePath = Join-Path $PSScriptRoot 'design_showcases/Gemma Design v5/config.json'
$state = Get-Content -LiteralPath $profilePath -Raw -Encoding UTF8 -ErrorAction Stop | ConvertFrom-Json
$previousConfig = $env:UNFSLOP_CONFIG
$previousOffline = $env:HF_HUB_OFFLINE
try {
    $env:UNFSLOP_CONFIG = $profilePath
    $env:HF_HUB_OFFLINE = '1'
    if ($args.Count -eq 0) { $args = @('check') }
    if ($args[0] -eq 'check') {
        $status = & $state.python (Join-Path $PSScriptRoot 'embeddinggemma.py') @args --offline --model $state.model --adapter $state.adapter --catalog $state.catalog
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        $resultObject = $status | ConvertFrom-Json
        $evaluation = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'design_showcases/Gemma Design v5/release.json') | ConvertFrom-Json
        if (!$resultObject.adapter -or $resultObject.fingerprint -ne $evaluation.fingerprint) {
            throw 'The loaded weights do not match the evaluated Gemma Design checkpoint.'
        }
        $resultObject | ConvertTo-Json -Depth 8
    } elseif ($args[0] -in 'embed','search') {
        & $state.python (Join-Path $PSScriptRoot 'embeddinggemma.py') @args --offline --model $state.model --adapter $state.adapter --catalog $state.catalog
    } else {
        & (Join-Path $PSScriptRoot 'target/release/unfslop.exe') @args
    }
    $result = $LASTEXITCODE
} finally {
    $env:UNFSLOP_CONFIG = $previousConfig
    $env:HF_HUB_OFFLINE = $previousOffline
}
exit $result
