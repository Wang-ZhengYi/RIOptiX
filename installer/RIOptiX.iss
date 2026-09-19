#ifndef MyAppVersion
  #define MyAppVersion "1.7.0"
#endif

#define MyAppName "RIOptiX"
#define MyAppExeName "RIOptiX.exe"

[Setup]
AppId={{14D0D687-C419-495D-9D55-6EA83777B5F3}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=RIOptiX Project
DefaultDirName={localappdata}\Programs\RIOptiX
DefaultGroupName=RIOptiX
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist\installer
OutputBaseFilename=RIOptiX-Setup-{#MyAppVersion}-x64
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
SetupLogging=yes
UninstallDisplayIcon={app}\{#MyAppExeName}
VersionInfoVersion={#MyAppVersion}.0
VersionInfoProductName=RIOptiX
VersionInfoDescription=RIOptiX Windows Installer

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式："; Flags: unchecked

[Files]
Source: "..\dist\RIOptiX\RIOptiX.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\RIOptiX\VERSION"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\RIOptiX\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\RIOptiX\NOTICE.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\RIOptiX\release-manifest.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\RIOptiX\bin\*"; DestDir: "{app}\bin"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\dist\RIOptiX\config\*"; DestDir: "{app}\config"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\dist\RIOptiX\runtime\*"; DestDir: "{app}\runtime"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\dist\RIOptiX\scripts\Configure-RIOptiX.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion
Source: "..\dist\RIOptiX\docs\*"; DestDir: "{app}\docs"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\RIOptiX"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{group}\配置 RIOptiX 环境"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\scripts\Configure-RIOptiX.ps1"" -InstallRoot ""{app}"""; WorkingDir: "{app}"
Name: "{autodesktop}\RIOptiX"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\scripts\Configure-RIOptiX.ps1"" -InstallRoot ""{app}"" -Silent"; StatusMsg: "正在检测显卡并配置 OptiX/CUDA 环境…"; Flags: runhidden waituntilterminated
Filename: "{app}\{#MyAppExeName}"; Description: "启动 RIOptiX"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{app}\environment-report.txt"
