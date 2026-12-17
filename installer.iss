[Setup]
AppId={{B8E7A4D2-5C31-4F9A-9E12-7A4D8B2C6E10}
AppName=Discord Mirror
AppVersion=1.17
AppPublisher=Discord Mirror
DefaultDirName={autopf}\Discord Mirror
DefaultGroupName=Discord Mirror
OutputDir=.
OutputBaseFilename=DiscordMirrorSetup
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
CloseApplications=yes
CloseApplicationsFilter=DiscordMirror.exe
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Additional icons:"
Name: "startupicon"; Description: "Run Discord Mirror automatically in the background at Windows startup"; GroupDescription: "Background & Startup:"

[InstallDelete]
Type: filesandordirs; Name: "{app}\*"

[Files]
Source: "DiscordMirror.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "build_deps\tesseract\*"; DestDir: "{app}\tesseract"; Flags: recursesubdirs ignoreversion
Source: "setup_ollama.bat"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Discord Mirror"; Filename: "{app}\DiscordMirror.exe"
Name: "{group}\Reinstall or Update AI Models"; Filename: "{app}\setup_ollama.bat"
Name: "{autodesktop}\Discord Mirror"; Filename: "{app}\DiscordMirror.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Discord Mirror"; ValueData: {app}\DiscordMirror.exe; Flags: uninsdeletevalue; Tasks: startupicon

[Run]
Filename: "{app}\setup_ollama.bat"; Description: "Install Ollama and download upgraded local AI & 3B Critic models"; StatusMsg: "Installing Ollama and downloading upgraded AI & Critic models..."; Flags: waituntilterminated postinstall
Filename: "{app}\DiscordMirror.exe"; Description: "Launch Discord Mirror (Background Tray & Monitor)"; Flags: nowait postinstall skipifsilent

[Code]
procedure StopRunningApp();
var
  ResultCode: Integer;
begin
  Exec('taskkill.exe', '/F /IM DiscordMirror.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

procedure RunUninstallKey(RootKey: Integer; SubKey: String);
var
  UninstallExe: String;
  InstallLoc: String;
  ResultCode: Integer;
begin
  if RegQueryStringValue(RootKey, SubKey, 'UninstallString', UninstallExe) then
  begin
    UninstallExe := RemoveQuotes(UninstallExe);
    if FileExists(UninstallExe) then
    begin
      Exec(UninstallExe, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    end;
  end;
  if RegQueryStringValue(RootKey, SubKey, 'InstallLocation', InstallLoc) then
  begin
    InstallLoc := RemoveBackslash(RemoveQuotes(InstallLoc));
    if (InstallLoc <> '') and DirExists(InstallLoc) then
    begin
      DelTree(InstallLoc, True, True, True);
    end;
  end;
end;

procedure RemovePreviousBuilds();
var
  AppDir: String;
  PfDir: String;
  LocalAppDir: String;
begin
  StopRunningApp();

  RunUninstallKey(HKLM, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\Discord Mirror_is1');
  RunUninstallKey(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\Discord Mirror_is1');
  RunUninstallKey(HKLM, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{B8E7A4D2-5C31-4F9A-9E12-7A4D8B2C6E10}_is1');
  RunUninstallKey(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{B8E7A4D2-5C31-4F9A-9E12-7A4D8B2C6E10}_is1');

  AppDir := RemoveBackslash(ExpandConstant('{app}'));
  if (AppDir <> '') and DirExists(AppDir) then
    DelTree(AppDir, True, True, True);

  PfDir := RemoveBackslash(ExpandConstant('{commonpf}\Discord Mirror'));
  if (PfDir <> '') and DirExists(PfDir) then
    DelTree(PfDir, True, True, True);

  LocalAppDir := RemoveBackslash(ExpandConstant('{localappdata}\Programs\Discord Mirror'));
  if (LocalAppDir <> '') and DirExists(LocalAppDir) then
    DelTree(LocalAppDir, True, True, True);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
  begin
    RemovePreviousBuilds();
  end;
end;
