; ==============================================================================
; Alternatywny skrypt Inno Setup 6 dla AC AIOCR Book Reader v2.2.0
; Domyślny, natywny instalator budowany bez zewnętrznych narzędzi tworzy skrypt:
;   powershell -ExecutionPolicy Bypass -File .\build_installer.ps1
; ==============================================================================

#define MyAppName "AC AIOCR Book Reader"
#define MyAppVersion "2.2.0"
#define MyAppPublisher "Aquarius Codex"
#define MyAppExeName "AC_AIOCR_Book_Reader.exe"

[Setup]
AppId={{8F5E3B10-4E9C-4A21-9D38-AC2200B00EAD}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
OutputDir=.
OutputBaseFilename=AC_AIOCR_Book_Reader_Setup_v{#MyAppVersion}
SetupIconFile=..\assets\book_reader.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "polish"; MessagesFile: "compiler:Languages\Polish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\portable\AC AIOCR Book Reader\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{userdesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{usersendto}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
