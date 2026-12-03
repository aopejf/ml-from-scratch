# Opens the workbook in Excel, lets Excel work out every formula, and compares the
# answers with the Python analysis in results.json. Needs Microsoft Excel on this computer.
#
#     powershell -File check_excel.ps1
#
# Nothing is saved: the workbook is closed without changes.

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$results = Get-Content (Join-Path $here "results.json") -Raw | ConvertFrom-Json
$excel = New-Object -ComObject Excel.Application
$excel.Visible = $false
$excel.DisplayAlerts = $false
$failed = $false

function Compare-Value($label, $excelValue, $pythonValue, $tolerance) {
    $gap = [math]::Abs([double]$excelValue - [double]$pythonValue)
    $ok = $gap -le $tolerance
    if (-not $ok) { $script:failed = $true }
    "{0} {1,-46} Excel {2,16:N4}   Python {3,16:N4}" -f $(if ($ok) { "ok  " } else { "FAIL" }), $label, [double]$excelValue, [double]$pythonValue
}

function Compare-Loan($s, $name, $python, $lossKey) {
    Compare-Value "$name monthly payment" $s.Range("B8").Value2 $python.monthly_payment 0.01
    Compare-Value "$name coverage in 2023" $s.Range("B20").Value2 $python.dscr_by_year."2023" 0.0001
    Compare-Value "$name coverage as it trades" $s.Range("B31").Value2 $python.dscr.as_it_trades 0.0001
    Compare-Value "$name coverage, revenue down" $s.Range("B32").Value2 $python.dscr.revenue_down 0.0001
    Compare-Value "$name coverage, rate up" $s.Range("B33").Value2 $python.dscr.rate_up 0.0001
    Compare-Value "$name coverage, both" $s.Range("B34").Value2 $python.dscr.both 0.0001
    Compare-Value "$name global coverage" $s.Range("B49").Value2 $python.global_dscr 0.0001
    Compare-Value "$name collateral over the loan" $s.Range("D55").Value2 $python.collateral_cover 0.0001
    Compare-Value "$name buyer's cash" $s.Range("B60").Value2 $python.buyer_cash_needed 1
    $row = 63
    foreach ($case in "calm", "base", "stress") {
        Compare-Value "$name expected loss, $case" $s.Range("E$row").Value2 $results.expected_loss.$case.$lossKey.total 1
        Compare-Value "$name lender's part, $case" $s.Range("F$row").Value2 $results.expected_loss.$case.$lossKey.lender 1
        $row++
    }
}

try {
    $book = $excel.Workbooks.Open((Join-Path $here "sba_underwriting.xlsx"), 0, $true)
    $s = $book.Worksheets.Item("Underwriting")
    $excel.Calculate()
    Compare-Loan $s "Request:" $results.request "on_request"
    Compare-Value "Largest loan that passes" $s.Range("B39").Value2 $results.decision.largest_loan 1
    Compare-Value "Loan to offer" $s.Range("B42").Value2 $results.decision.loan 0
    if ($s.Range("B41").Value2 -ne $results.decision.decision) { $failed = $true; "FAIL decision: Excel says $($s.Range('B41').Value2), Python says $($results.decision.decision)" }
    else { "ok   decision: $($results.decision.decision)" }
    if ($results.offer) {
        $s.Range("B5").Value2 = $results.offer.loan
        $excel.Calculate()
        Compare-Loan $s "Offer:" $results.offer "on_decision"
        if ($s.Range("B41").Value2 -ne "approve") { $failed = $true; "FAIL the offer should pass its own tests" } else { "ok   the offer passes its own tests" }
    }
    $errors = 0
    foreach ($sheet in $book.Worksheets) {
        try { $errors += $sheet.UsedRange.SpecialCells(-4123, 16).Count } catch { }
    }
    if ($errors -gt 0) { $failed = $true }
    "{0} cells showing an Excel error: {1}" -f $(if ($errors -eq 0) { "ok  " } else { "FAIL" }), $errors
}
finally {
    if ($book) { $book.Close($false) }
    $excel.Quit()
    [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($excel)
}
if ($failed) { "Some checks failed."; exit 1 } else { "Excel and Python agree." }
