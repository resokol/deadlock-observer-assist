#if Product == "dpm"
  #define Title "Deadlock POV Manager"
  #define Binary "DeadlockPOVManager"
  #define OutputName "Deadlock-POV-Manager"
  #define ProductId "{{552E69B7-7A89-4D50-A103-4C4B1F0ED4D4}"
#else
  #define Title "Deadlock Stat Manager"
  #define Binary "DeadlockStatManager"
  #define OutputName "Deadlock-Stat-Manager"
  #define ProductId "{{1187B883-F15B-4E2A-B9EC-BA2EB6D503ED}"
#endif

[Setup]
AppId={#ProductId}
AppName={#Title}
AppVersion={#Version}
AppPublisher={#Title}
DefaultDirName={localappdata}\Programs\{#Title}
DefaultGroupName={#Title}
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\{#Binary}.exe
SetupIconFile={#IconFile}
OutputDir={#OutDir}
OutputBaseFilename={#OutputName}-Setup-{#Version}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplicationsFilter={#Binary}.exe
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#AppDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#if Product == "dpm"
Source: "{#AssetDir}\GameIcons\catalog.json"; DestDir: "{localappdata}\DeadlockHUDManager\GameIcons"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "{#AssetDir}\GameIcons\icons-*.webp"; DestDir: "{localappdata}\DeadlockHUDManager\GameIcons"; Flags: onlyifdoesntexist uninsneveruninstall
#endif

[Icons]
Name: "{autoprograms}\{#Title}"; Filename: "{app}\{#Binary}.exe"
Name: "{autodesktop}\{#Title}"; Filename: "{app}\{#Binary}.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\{#Binary}.exe"; Description: "{cm:LaunchProgram,{#Title}}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\{#Binary}.exe"; Flags: nowait skipifnotsilent; Check: RestartAfterManagerUpdate

[Code]
#include "update_mode.iss"
