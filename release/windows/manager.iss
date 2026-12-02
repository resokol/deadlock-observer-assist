[Setup]
#ifdef SetupArchX64
SetupArchitecture=x64
#endif
AppId={{DB4ECEFE-0BE6-45D3-9A49-FCD9F0400470}
AppName=Deadlock HUD Manager
AppVersion={#Version}
AppPublisher=Deadlock HUD Manager
DefaultDirName={localappdata}\Programs\Deadlock HUD Manager
DefaultGroupName=Deadlock HUD Manager
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\DeadlockHUDManager.exe
SetupIconFile={#IconFile}
OutputDir={#OutDir}
OutputBaseFilename=Deadlock-HUD-Manager-Setup-{#Version}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplicationsFilter=DeadlockHUDManager.exe
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#AppDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#AssetDir}\Panorama\*.vpk"; DestDir: "{app}\Panorama\{#Version}"; Flags: ignoreversion
Source: "{#AssetDir}\GameIcons\catalog.json"; DestDir: "{localappdata}\DeadlockHUDManager\GameIcons"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "{#AssetDir}\GameIcons\icons-*.webp"; DestDir: "{localappdata}\DeadlockHUDManager\GameIcons"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "{#AssetDir}\HUDs\*.zip"; DestDir: "{localappdata}\DeadlockHUDManager\HUDs"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "{#AssetDir}\HUDs\battle-report.zip"; DestDir: "{app}\StockHUDs"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Deadlock HUD Manager"; Filename: "{app}\DeadlockHUDManager.exe"
Name: "{autodesktop}\Deadlock HUD Manager"; Filename: "{app}\DeadlockHUDManager.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\DeadlockHUDManager.exe"; Description: "{cm:LaunchProgram,Deadlock HUD Manager}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\DeadlockHUDManager.exe"; Flags: nowait skipifnotsilent; Check: RestartAfterManagerUpdate

[Code]
#include "update_mode.iss"
