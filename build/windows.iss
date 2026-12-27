; Build with windows_setup.py. Each setup contains one verified app, including its tools.
[Setup]
AppId=blossqt.{#Slug}
AppName={#Name}
AppVersion={#Version}
AppPublisher=blossqt
AppPublisherURL=https://github.com/{#Repo}
AppUpdatesURL=https://github.com/{#Repo}/releases/latest
VersionInfoVersion={#Version}.0
VersionInfoDescription={#Name} Setup
DefaultDirName={localappdata}\Programs\{#Name}
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableWelcomePage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#Exe}
Uninstallable=not Portable
UsePreviousAppDir=no
UsePreviousLanguage=no
UsePreviousSetupType=no
UsePreviousTasks=no
OutputBaseFilename={#Slug}-Setup
OutputDir={#OutDir}
WizardStyle=modern
Compression=lzma2/fast
SolidCompression=no
CloseApplications=yes
RestartApplications=no
SetupLogging=no

[Files]
Source: "{#SourceTree}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\{#Name}"; Filename: "{app}\{#Exe}"; WorkingDir: "{app}"; Check: not Portable

[Run]
Filename: "{app}\{#Exe}"; WorkingDir: "{app}"; Description: "Open {#Name}"; Flags: postinstall nowait skipifsilent unchecked

[Code]
function Portable: Boolean;
begin
  Result := ExpandConstant('{param:PORTABLE|0}') = '1';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Existing, Incoming: Int64;
  Target: String;
begin
  Result := '';
  Target := ExpandConstant('{app}\{#Exe}');
  if GetPackedVersion(Target, Existing) and StrToVersion('{#Version}.0', Incoming) then
    if ComparePackedVersion(Existing, Incoming) > 0 then
      Result := 'A newer version of {#Name} is installed. Download the latest setup to continue.';
end;
