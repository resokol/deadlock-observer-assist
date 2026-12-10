#define DatabaseProduct "DHM"
#define DatabaseDefault "{localappdata}\DeadlockHUDManager"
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
DisableDirPage=no
UsePreviousAppDir=yes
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

[CustomMessages]
english.DatabaseTitle=Database storage
english.DatabaseSubtitle=Choose a separate folder for the database.
english.DatabaseDescription=Choose an empty folder. Existing database files are copied on the next app launch; the originals are kept.
english.DatabaseFolder=Database folder
russian.DatabaseTitle=Хранение базы данных
russian.DatabaseSubtitle=Выберите отдельную папку для базы данных.
russian.DatabaseDescription=Выберите пустую папку. При первом запуске база будет скопирована, исходные данные сохранятся.
russian.DatabaseFolder=Папка базы данных

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#AppDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#StandaloneStatsMod}"; DestDir: "{app}\ModManager"; Flags: ignoreversion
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

#include "database_directory.iss"
