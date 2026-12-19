; Inno Setup script for BackOfficePro. Built by .github/workflows/build.yml:
;   ISCC.exe /DAppVersion=2.51.0 installer\BackOfficePro.iss
#ifndef AppVersion
  #error AppVersion must be passed on the command line: /DAppVersion=x.y.z
#endif

[Setup]
; Never change AppId: it is how Windows recognises an upgrade of the same app.
AppId={{8A4E5B1C-3D7F-4C62-9E0A-5B2F6D1C7E94}
AppName=BackOfficePro
AppVersion={#AppVersion}
AppPublisher=BackOfficePro
; Per-user install: no administrator password, and the app can update itself.
; Data is kept elsewhere (%LOCALAPPDATA%\BackOfficePro\data), so installing,
; updating and uninstalling never touch it.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\BackOfficePro
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=BackOfficePro-Setup-{#AppVersion}
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\BackOfficePro.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"

[InstallDelete]
; Start every install from a clean program folder so nothing left over from an
; older version can be picked up. Your data is not in this folder.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\BackOfficePro\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\BackOfficePro"; Filename: "{app}\BackOfficePro.exe"
Name: "{autodesktop}\BackOfficePro"; Filename: "{app}\BackOfficePro.exe"; Tasks: desktopicon

[Run]
; Silent installs (the in-app updater) reopen the app themselves, so this is
; only for someone running the installer by hand.
Filename: "{app}\BackOfficePro.exe"; Description: "Open BackOfficePro"; Flags: nowait postinstall skipifsilent
