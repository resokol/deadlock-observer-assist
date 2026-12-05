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
DisableDirPage=no
UsePreviousAppDir=yes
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

#if Product == "dsm"
  #define DatabaseProduct "DSM"
  #define DatabaseDefault "{%USERPROFILE}\.deadlock-stat-manager"
[CustomMessages]
english.DatabaseTitle=Database storage
english.DatabaseSubtitle=Choose a separate folder for the database.
english.DatabaseDescription=Choose an empty folder. Existing database files are copied on the next app launch; the originals are kept.
english.DatabaseFolder=Database folder
russian.DatabaseTitle=Хранение базы данных
russian.DatabaseSubtitle=Выберите отдельную папку для базы данных.
russian.DatabaseDescription=Выберите пустую папку. При первом запуске база будет скопирована, исходные данные сохранятся.
russian.DatabaseFolder=Папка базы данных
#endif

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

#if Product == "dsm"
#include "database_directory.iss"
#endif
