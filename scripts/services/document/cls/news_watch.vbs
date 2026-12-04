' news_watch.vbs - intraday news watch (no popup; log + exit code)
' ASCII only. Run via: wscript.exe //B "C:\Users\admin\dev\investment-tool\scripts\services\document\cls\news_watch.vbs"
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "C:\Users\admin\dev\investment-tool"
sh.Run "cmd /c C:\Users\admin\dev\investment-tool\scripts\.venv\Scripts\python.exe -X utf8 scripts\services\document\cls\news_watch.py >> scripts\temp\news_watch.log 2>&1", 0, True
