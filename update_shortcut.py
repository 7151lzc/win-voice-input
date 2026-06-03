import os
from win32com.client import Dispatch
ws = Dispatch('WScript.Shell')
s = ws.CreateShortCut(os.path.join(r'D:\Desktop', '语音输入法.lnk'))
s.TargetPath = r'D:\Desktop\语音输入法.exe'
s.WorkingDirectory = r'D:\Desktop'
s.Description = '语音输入法 v1.0 - Alt + 录音键'
s.Save()
print('Shortcut OK')
