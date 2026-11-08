' temp_ttl.vbs — 每周日 03:00 清理 scripts/temp 日志(7天)/备份(30天); 零弹窗
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "C:\Users\admin\dev\investment-tool"
sh.Run "cmd /c scripts\.venv\Scripts\python.exe -X utf8 scripts\engine\review\health\temp_ttl.py --apply >> scripts\temp\temp_ttl.log 2>&1", 0, False
