; Gỡ cài đặt Reels Auto Poster: xóa sạch app (chương trình + dữ liệu + tự chạy cùng Windows).
; KHÔNG chạy khi chỉ là cập nhật (cài bản mới đè bản cũ) -> giữ nguyên SQLite, token, cấu hình.
!macro customUnInstall
  ${ifNot} ${isUpdated}
    ; tắt server Python của app (nếu còn) để xóa được file SQLite
    nsExec::Exec `powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { $$_.ExecutablePath -like '$LOCALAPPDATA\ReelsAutoPoster\*' } | ForEach-Object { taskkill /PID $$_.ProcessId /T /F }"`
    Sleep 1500
    RMDir /r "$LOCALAPPDATA\ReelsAutoPoster"
    RMDir /r "$APPDATA\Reels Auto Poster"
    DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "local.reelsautoposter"
  ${endIf}
!macroend
