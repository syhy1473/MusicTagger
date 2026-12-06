; 歌曲补全 安装程序脚本（Inno Setup 6）
; 用 scripts\build_setup.py 调用，也可直接：
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" scripts\setup.iss /DStageDir=... /DOutDir=...

#ifndef StageDir
  #define StageDir "..\.tmp\stage_lite\歌曲补全-无音源版"
#endif
#ifndef OutDir
  #define OutDir "..\dist"
#endif
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#ifndef ExeName
  #define ExeName "歌曲补全.exe"
#endif

[Setup]
AppId={{8F3C1A64-2D75-4B9E-9C31-7A5F2E8B4D10}
AppName=歌曲补全
AppVersion={#AppVersion}
AppVerName=歌曲补全 {#AppVersion}
AppPublisher=歌曲补全
AppPublisherURL=https://github.com/
DefaultDirName={autopf}\歌曲补全
DefaultGroupName=歌曲补全
DisableProgramGroupPage=yes
OutputDir={#OutDir}
OutputBaseFilename=歌曲补全-安装版-v{#AppVersion}
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#ExeName}
UninstallDisplayName=歌曲补全
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
AllowNoIcons=yes
DisableWelcomePage=no
LicenseFile=

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式："; Flags: checkedonce
Name: "quicklaunchicon"; Description: "创建快速启动栏图标"; GroupDescription: "快捷方式："; Flags: unchecked

[Files]
; 整个绿色版目录原样装进去（含 _internal 里的 Qt、Python、Node 桥接与 node_modules）
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\歌曲补全"; Filename: "{app}\{#ExeName}"
Name: "{group}\卸载 歌曲补全"; Filename: "{uninstallexe}"
Name: "{autodesktop}\歌曲补全"; Filename: "{app}\{#ExeName}"; Tasks: desktopicon
Name: "{userappdata}\Microsoft\Internet Explorer\Quick Launch\歌曲补全"; Filename: "{app}\{#ExeName}"; Tasks: quicklaunchicon

[Run]
Filename: "{app}\{#ExeName}"; Description: "立即运行 歌曲补全"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 只清安装目录里的运行时残留，用户数据在 %APPDATA% 里，卸载不动
Type: filesandordirs; Name: "{app}\_internal\__pycache__"
