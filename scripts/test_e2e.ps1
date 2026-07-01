# End-to-end test runner.
#
# Usage (from project root, with backend running):
#   .\backend\scripts\test_e2e.ps1
#
# This will:
#   1. Seed a fake campaign + lead
#   2. Fire each canned reply scenario through the pipeline
#   3. Show every draft Claude produced
#   4. Approve one of them (simulating Slack click)

$base = "http://localhost:8000"

Write-Host "`n[1/4] Seeding fake campaign + lead..." -ForegroundColor Cyan
$seed = Invoke-RestMethod -Method Post -Uri "$base/test/seed"
$seed | ConvertTo-Json

Write-Host "`n[2/4] Fetching canned scenarios..." -ForegroundColor Cyan
$scenarios = Invoke-RestMethod -Uri "$base/test/scenarios"
$scenarios | ConvertTo-Json

Write-Host "`n[3/4] Firing each scenario through the reply pipeline..." -ForegroundColor Cyan
foreach ($intent in $scenarios.PSObject.Properties.Name) {
    $body = $scenarios.$intent
    Write-Host "`n  --- $intent ---" -ForegroundColor Yellow
    Write-Host "  reply: $body"
    $resp = Invoke-RestMethod -Method Post -Uri "$base/test/reply" `
        -Body (@{ reply_body = $body } | ConvertTo-Json) `
        -ContentType "application/json"
    $resp | ConvertTo-Json
}

Write-Host "`n[4/4] Listing all drafts produced..." -ForegroundColor Cyan
$drafts = Invoke-RestMethod -Uri "$base/test/drafts"
$drafts | ForEach-Object {
    Write-Host "`n  Draft #$($_.id) [$($_.status)] intent=$($_.intent)" -ForegroundColor Green
    Write-Host "  $($_.draft_text)"
}

if ($drafts.Count -gt 0) {
    $firstId = $drafts[0].id
    Write-Host "`n[bonus] Approving draft #$firstId (simulating Slack 'Send' click)..." -ForegroundColor Cyan
    $approve = Invoke-RestMethod -Method Post -Uri "$base/test/approve" `
        -Body (@{ draft_id = $firstId } | ConvertTo-Json) `
        -ContentType "application/json"
    $approve | ConvertTo-Json
}

Write-Host "`n✔ Done. Check the backend logs to see [DRY-RUN] Slack/Smartlead calls." -ForegroundColor Green
