#Requires -RunAsAdministrator
# agent/install.ps1 — Cài OGK Agent thủ công (tương đương trình cài OGK-Kids-Setup.exe).
# CHỈ chạy trên máy ảo hoặc máy thật sự giao cho trẻ. Muốn xem thử trên máy mình: run_demo.ps1 (không khóa máy).
# Gỡ: agent\uninstall.ps1
# Chạy trong PowerShell "Run as Administrator":
#   powershell -ExecutionPolicy Bypass -File agent\install.ps1 -Server https://192.168.1.10:8443 -Code K7QM-2XPA [-CaFile certs\ca.crt] [-ManageNetwork]
param(
  [Parameter(Mandatory=$true)][string]$Server,
  [Parameter(Mandatory=$true)][string]$Code,
  [string]$CaFile = "",
  [string]$PinSha256 = "",
  [string[]]$Upstream = @("1.1.1.3", "1.0.0.3"),  # resolver lọc cho gia đình (Cloudflare)
  [switch]$ManageNetwork
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { $Py = "python" }
$Data = Join-Path $env:ProgramData "OGK"
$Uninstall = Join-Path $PSScriptRoot "uninstall.ps1"

if (Get-Service OGKAgent -ErrorAction SilentlyContinue) { throw "Máy đã cài OGKAgent. Chạy agent\uninstall.ps1 trước rồi cài lại." }

# Hỏi trước khi đổi bất cứ thứ gì: đã có người cài nhầm lên máy đang dùng và bị khóa, không tắt được.
$pc = Get-CimInstance Win32_ComputerSystem
$isVm = "$($pc.Manufacturer) $($pc.Model)" -match "Virtual|VMware|QEMU|KVM|Xen|Parallels"
Write-Host ""
if (-not $isVm) { Write-Host "CẢNH BÁO: đây là MÁY THẬT, không phải máy ảo." -ForegroundColor Red }
Write-Host @"
Sau khi cài, máy này sẽ:
  - BỊ KHÓA khi hết giờ, mở ra khoảng 30 giây lại khóa, kể cả với tài khoản của bạn
  - tự bật lại agent mỗi khi bị tắt và mỗi lần mở máy
Gỡ:        powershell -ExecutionPolicy Bypass -File "$Uninstall"
Bị khóa, không kịp gõ lệnh: vào Safe Mode (Shift + Restart, phím 4), mở PowerShell quyền admin, gõ
           sc.exe config OGKAgent start= disabled
           rồi khởi động lại và chạy lệnh gỡ ở trên. HÃY CHỤP LẠI MÀN HÌNH NÀY.
"@
if ((Read-Host "Gõ CAI THAT để tiếp tục, phím khác để thoát") -ne "CAI THAT") { Write-Host "Đã thoát, chưa thay đổi gì."; return }

Write-Host "1) Tạo $Data và đặt ACL chỉ SYSTEM (S-1-5-18) + Administrators (S-1-5-32-544)"
New-Item -ItemType Directory -Force $Data | Out-Null
icacls $Data /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" | Out-Null

# Upstream là IP DUY NHẤT được luật firewall chừa ra cổng 53/443. Không lấy DNS gốc của card mạng (thường là
# 8.8.8.8 hay router): trẻ sẽ hỏi thẳng IP đó để vượt agent (M3). Resolver gia đình thì chỗ chừa vẫn được lọc.
Write-Host "2) Upstream DNS của agent: $($Upstream -join ', ')"
$cfg = @{ server_url = $Server; upstreams = @($Upstream); enforce = $true; manage_network = [bool]$ManageNetwork;
          ca_file = $(if ($CaFile) { (Resolve-Path $CaFile).Path } else { $null });
          pin_sha256 = $(if ($PinSha256) { $PinSha256 } else { $null }) }
$cfg | ConvertTo-Json | Set-Content -Encoding utf8 (Join-Path $Data "config.json")

Write-Host "3) Ghép đôi với server bằng mã $Code"
& $Py -m agent.run_agent --data-dir $Data enroll --code $Code --server $Server
if ($LASTEXITCODE -ne 0) { throw "Ghép đôi thất bại" }

# Từ đây trở đi lỗi ở bước nào cũng tự gỡ hết, không để máy ở trạng thái nửa vời (bị khóa hoặc mất mạng).
try {
Write-Host "4) Cài Windows Service OGKAgent (LocalSystem, tự khởi động) + recovery: restart sau 5 giây x3, reset sau 1 ngày"
& $Py (Join-Path $Root "agent\service.py") --startup auto install
sc.exe failure OGKAgent reset= 86400 actions= restart/5000/restart/5000/restart/5000 | Out-Null

# Khởi động và thử TRƯỚC khi đổi mạng: lệnh "Mở khóa" của phụ huynh đi qua WebSocket, kênh này không thông thì
# máy đã khóa là không ai mở được từ xa.
$log = Join-Path $Data "agent.log"
$old = if (Test-Path $log) { @(Get-Content $log -Encoding UTF8).Count } else { 0 }
& $Py (Join-Path $Root "agent\service.py") start
Write-Host "   Chờ dịch vụ nối được kênh mở khóa với server (tối đa 90 giây)..."
$wsOk = $false; $dnsOk = $false
for ($i = 0; $i -lt 45 -and -not ($wsOk -and $dnsOk); $i++) {
  Start-Sleep -Seconds 2
  if (Test-Path $log) {
    $wsOk = [bool](Get-Content $log -Encoding UTF8 | Select-Object -Skip $old | Select-String -SimpleMatch "WebSocket lệnh khẩn đã kết nối") }
  $dnsOk = [bool](Resolve-DnsName example.com -Type A -Server 127.0.0.1 -DnsOnly -ErrorAction SilentlyContinue)
}
if (-not $wsOk) { throw "Dịch vụ không nối được kênh mở khóa với $Server" }
if (-not $dnsOk) { throw "DNS proxy 127.0.0.1:53 không trả lời, máy sẽ mất mạng" }

if ($ManageNetwork) {
  Write-Host "5) Đặt DNS mọi card mạng = 127.0.0.1, luật firewall chặn DoT/53/DoH-IP, policy trình duyệt tắt DoH"
  Get-NetAdapter | Where-Object Status -eq "Up" | ForEach-Object {
    Set-DnsClientServerAddress -InterfaceIndex $_.ifIndex -ServerAddresses 127.0.0.1 }
  & $Py -c "from agent import netguard, config; import json; c=json.load(open(r'$Data\config.json',encoding='utf-8-sig')); netguard.apply_all(c['upstreams'], dry_run=False)"
  ipconfig /flushdns | Out-Null
}

Write-Host "6) Tray OGK Kids tự chạy khi trẻ đăng nhập (HKLM Run — mọi người dùng, trẻ không xóa được)"
# Gọi bằng đường dẫn tệp: mục Run chạy từ System32 nên "-m agent.tray.app" không tìm thấy gói agent. Không truyền
# --data-dir: trẻ không đọc được $Data (ACL ở bước 1), Tray nói chuyện với dịch vụ qua Named Pipe.
$pyw = $Py -replace "python.exe$", "pythonw.exe"
$tray = Join-Path $Root "agent\tray\app.py"
New-ItemProperty -Path "HKLM:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "OGKKids" -Force `
  -Value "`"$pyw`" `"$tray`"" | Out-Null
# Tray chạy bằng tài khoản của TRẺ: Python và thư mục dự án nằm trong C:\Users\<phụ huynh> thì trẻ không mở được.
$cfgVenv = Join-Path $Root ".venv\pyvenv.cfg"
$PyHome = if (Test-Path $cfgVenv) { (Select-String -Path $cfgVenv -Pattern '^home\s*=\s*(.+)$').Matches[0].Groups[1].Value.Trim() } else { "" }
foreach ($dir in @($Root, $PyHome)) {
  if ($dir -like "$env:SystemDrive\Users\*") {
    Write-Warning "$dir nằm trong hồ sơ người dùng: tài khoản của trẻ có thể không mở được OGK Kids. Cài Python 'cho mọi người dùng' và đặt dự án ở chỗ chung, ví dụ C:\OGK." }
}

} catch {
  Write-Warning "Cài đặt thất bại: $_. Đang tự gỡ để máy trở lại bình thường..."
  & $Uninstall
  throw "Đã hủy cài đặt. Xem $Data\agent.log, sửa lỗi rồi cài lại với mã ghép MỚI."
}
Write-Host "Xong, kênh mở khóa và DNS đã thử thành công. Gỡ: agent\uninstall.ps1"
