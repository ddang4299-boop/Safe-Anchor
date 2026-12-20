#Requires -RunAsAdministrator
# agent/uninstall.ps1 — Gỡ sạch mọi thứ install.ps1 đã đặt lên máy. Chạy trong PowerShell "Run as Administrator":
#   powershell -ExecutionPolicy Bypass -File agent\uninstall.ps1
# Máy bị khóa liên tục, không kịp gõ lệnh: xem "Cứu máy" trong agent/INSTALL.md (Safe Mode).
# Các bước độc lập: một bước lỗi thì vẫn chạy tiếp các bước sau. Chạy lại nhiều lần không sao.
$ErrorActionPreference = "Continue"

Write-Host "1) Tắt và xóa dịch vụ OGKAgent"
$svc = Get-CimInstance Win32_Service -Filter "Name='OGKAgent'"
if ($svc) {
  # Phải disabled TRƯỚC khi dừng: dịch vụ được cài để Windows tự bật lại sau 5 giây.
  sc.exe config OGKAgent start= disabled | Out-Null
  if ($svc.ProcessId) { Stop-Process -Id $svc.ProcessId -Force }
  sc.exe delete OGKAgent | Out-Null
}

Write-Host "2) Bỏ tự chạy và đóng OGK Kids, đóng agent chạy ở cửa sổ console"
Remove-ItemProperty "HKLM:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "OGKKids" -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process | Where-Object {
  $_.Name -like "python*" -and $_.CommandLine -match "agent\\tray\\app\.py|agent\.tray\.app|agent\.run_agent"
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

# Cần CẢ bước 3 và 4: chỉ trả DNS mà còn luật firewall thì DNS của router vẫn bị chặn cổng 53 => vẫn mất mạng.
Write-Host "3) Trả DNS card mạng về tự động (DHCP)"
Get-DnsClientServerAddress -AddressFamily IPv4 | Where-Object { $_.ServerAddresses -contains "127.0.0.1" } |
  ForEach-Object { Set-DnsClientServerAddress -InterfaceIndex $_.InterfaceIndex -ResetServerAddresses }

Write-Host "4) Xóa luật firewall OGK-*"
Get-NetFirewallRule -DisplayName "OGK-*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule

Write-Host "5) Bỏ policy tắt DoH của trình duyệt"
$policies = @(
  @("SOFTWARE\Policies\Google\Chrome", "DnsOverHttpsMode"),
  @("SOFTWARE\Policies\Microsoft\Edge", "DnsOverHttpsMode"),
  @("SOFTWARE\Policies\Mozilla\Firefox\DNSOverHTTPS", "Enabled"),
  @("SOFTWARE\Policies\Mozilla\Firefox\DNSOverHTTPS", "Locked"),
  @("SOFTWARE\Policies\BraveSoftware\Brave", "DnsOverHttpsMode"))
foreach ($p in $policies) { Remove-ItemProperty "HKLM:\$($p[0])" -Name $p[1] -ErrorAction SilentlyContinue }
ipconfig /flushdns | Out-Null

# Kiểm tra lại thay vì tin là đã xong
$left = @()
if (Get-CimInstance Win32_Service -Filter "Name='OGKAgent'") { $left += "dịch vụ OGKAgent (khởi động lại máy là mất)" }
if (Get-DnsClientServerAddress -AddressFamily IPv4 | Where-Object { $_.ServerAddresses -contains "127.0.0.1" }) { $left += "DNS 127.0.0.1" }
if (Get-NetFirewallRule -DisplayName "OGK-*" -ErrorAction SilentlyContinue) { $left += "luật firewall OGK-*" }
if ($left) { Write-Warning "Còn sót: $($left -join ', '). Khởi động lại máy rồi chạy lại script này." }
else { Write-Host "Đã gỡ sạch. Nhật ký còn ở $env:ProgramData\OGK\agent.log (xóa thư mục này nếu không cần)." }
