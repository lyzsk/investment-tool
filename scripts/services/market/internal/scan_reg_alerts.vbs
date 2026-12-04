' scan_reg_alerts.vbs - premarket regulatory notice scan (no popup; log + exit code)
' ASCII only.
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "C:\Users\admin\dev\investment-tool"
sh.Run "cmd /c C:\Users\admin\dev\investment-tool\scripts\.venv\Scripts\python.exe -X utf8 scripts\services\market\internal\scan_reg_alerts.py --push >> scripts\temp\scan_reg_alerts.log 2>&1", 0, True
