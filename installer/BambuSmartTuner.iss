#ifndef MyAppVersion
  #error Set MyAppVersion with /DMyAppVersion=x.y.z
#endif

[Setup]
AppId={{8E9A7F2C-5C31-4B8F-9A42-7B9E0B7B1301}
AppName=Bambu Smart Tuner
AppVersion={#MyAppVersion}
DefaultDirName={autopf}\Bambu Smart Tuner
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\BambuSmartTuner.exe
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
RestartApplications=no
SetupIconFile=..\assets\app.ico
OutputDir=..\release
OutputBaseFilename=BambuSmartTuner-Setup-v{#MyAppVersion}-win64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Files]
Source: "..\dist\BambuSmartTuner\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "install_mode.txt"; DestDir: "{app}"; Flags: ignoreversion

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "{cm:AdditionalIcons}"

[Icons]
Name: "{autoprograms}\Bambu Smart Tuner"; Filename: "{app}\BambuSmartTuner.exe"
Name: "{autodesktop}\Bambu Smart Tuner"; Filename: "{app}\BambuSmartTuner.exe"; Tasks: desktopicon

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  RuleFile, BackupBase, BackupFile: String;
  Suffix: Integer;
begin
  Result := '';
  RuleFile := ExpandConstant('{app}\rules\BambuRules.json');
  if not FileExists(RuleFile) then
    Exit;

  BackupBase := RuleFile + '.bak.' + GetDateTimeString('yyyymmdd-hhnnss', '-', ':');
  BackupFile := BackupBase;
  Suffix := 0;
  while FileExists(BackupFile) do
  begin
    Suffix := Suffix + 1;
    BackupFile := BackupBase + '.' + IntToStr(Suffix);
  end;

  if not FileCopy(RuleFile, BackupFile, True) then
    Result := 'Setup could not back up your rules to ' + BackupFile;
end;
