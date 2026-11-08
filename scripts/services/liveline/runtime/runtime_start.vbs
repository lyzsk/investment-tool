' live v2 独立机械 runtime：只确保 signals + push_bus；不启动 v1 orchestrator / paper 链。
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "C:\Users\admin\dev\investment-tool"
sh.Run "cmd /c scripts\.venv\Scripts\python.exe -X utf8 scripts\services\liveline\runtime\runtime.py --ensure >> scripts\temp\liveline_runtime.out 2>&1", 0, False
