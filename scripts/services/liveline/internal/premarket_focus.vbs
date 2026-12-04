' premarket_focus.vbs - 09:00 focus card fallback (no popup; log + exit code)
' ASCII only. Run via: wscript.exe //B "C:\Users\admin\dev\investment-tool\scripts\services\liveline\internal\premarket_focus.vbs"
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "C:\Users\admin\dev\investment-tool"
' 11/6: 原来是 False(异步), Task Scheduler 在 wscript 退出后会把子进程一起结束,
'        导致 09:00 兜底只留下锁、没推送; 改成 True 等子进程跑完再退出。
sh.Run "cmd /c C:\Users\admin\anaconda3\python.exe -X utf8 scripts\services\liveline\internal\premarket_focus.py --ensure --push >> scripts\temp\premarket_focus.log 2>&1", 0, True
