; Inno Setup script for the ImageSorter installer (https://jrsoftware.org/isinfo.php).
;
; Built by packaging\build_windows.ps1 after the app folder dist\ImageSorter exists:
;   ISCC.exe /DAppVersion=0.3.0 packaging\ImageSorter.iss
; gives dist\ImageSorter-0.3.0-setup.exe.
;
; - Installs for the current user only, without administrator rights, to
;   %LOCALAPPDATA%\Programs\ImageSorter (the setup offers "all users" too).
; - Installing a newer version over an older one keeps the library index,
;   previews and downloaded models: they live in %LOCALAPPDATA%\ImageSorter.
; - Uninstalling asks whether to delete that folder too; the answer is No unless
;   the user picks Yes, and a silent uninstall never deletes it.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "ImageSorter"
#define AppExe "ImageSorter.exe"
#define AppSource "..\dist\ImageSorter"

[Setup]
; Never change the AppId: Windows uses it to find an installed ImageSorter to update.
AppId={{6E0B3C1F-4B9D-4C7E-9A3E-1D52F7C08A41}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=patschgo
AppCopyright=Copyright (C) 2026 patschgo
AppPublisherURL=https://github.com/patschgoo/ImageSorter
AppSupportURL=https://github.com/patschgoo/ImageSorter/issues
AppUpdatesURL=https://github.com/patschgoo/ImageSorter/releases
VersionInfoVersion={#AppVersion}
VersionInfoDescription={#AppName} setup
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
DisableReadyPage=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.18362
; Set by the app while it runs: setup and uninstall ask to close it first.
AppMutex=ImageSorterRunning
CloseApplications=yes
RestartApplications=no
SetupIconFile=ImageSorter.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
OutputDir=..\dist
OutputBaseFilename={#AppName}-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=4

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; Libraries of the previous version: a newer one may not have every file the old one had.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#AppSource}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
; "Update now" in ImageSorter runs this setup with /SILENT /RELAUNCH=1: start ImageSorter again afterwards.
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: RelaunchAfterUpdate

[Registry]
; "Start with Windows" (Settings, off at first) is written by the app itself; take it away on uninstall.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "{#AppName}"; Flags: uninsdeletevalue dontcreatekey

[UninstallRun]
; Take ImageSorter out of Claude Desktop's settings (if it was added there), so Claude Desktop
; does not keep trying to start a program that is gone.
Filename: "{app}\ImageSorter-mcp.exe"; Parameters: "--remove-from-claude-desktop"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveFromClaudeDesktop"

[UninstallDelete]
; Files the app writes next to itself (none today, but be tidy).
Type: dirifempty; Name: "{app}"

[CustomMessages]
english.DeleteData=Also delete your ImageSorter library index?%n%nThis deletes the index, the previews, the people you named and the downloaded AI models in%n%n%1%n%nYour photos and videos are not touched. Choose No to keep everything for a later install.
german.DeleteData=Auch den ImageSorter-Index löschen?%n%nDas löscht den Index, die Vorschaubilder, die benannten Personen und die heruntergeladenen KI-Modelle in%n%n%1%n%nDeine Fotos und Videos bleiben unverändert. Wähle Nein, um alles für eine spätere Installation zu behalten.

[Code]
function RelaunchAfterUpdate(): Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:RELAUNCH|0}') = '1');
end;

function DataDir(): String;
begin
  Result := ExpandConstant('{localappdata}\{#AppName}');
end;

function MultiByteToWideChar(CodePage: UINT; Flags: DWORD; const Str: AnsiString; Len: Integer; Wide: String; WideLen: Integer): Integer;
  external 'MultiByteToWideChar@kernel32.dll stdcall';

function MovedDataDir(): String;
{ Where the index was moved to in Settings (index-location.txt, UTF-8), if it is there now. Only a folder
  that ImageSorter made itself: it is always called ImageSorter and has the index in it. }
var
  Raw: AnsiString;
  Len: Integer;
begin
  Result := '';
  if not LoadStringFromFile(DataDir() + '\index-location.txt', Raw) then
    Exit;
  Len := MultiByteToWideChar(65001, 0, Raw, Length(Raw), '', 0);
  if Len <= 0 then
    Exit;
  SetLength(Result, Len);
  MultiByteToWideChar(65001, 0, Raw, Length(Raw), Result, Len);
  Result := RemoveBackslashUnlessRoot(Trim(Result));
  if (CompareText(ExtractFileName(Result), '{#AppName}') <> 0) or (not FileExists(Result + '\index.sqlite')) then
    Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Moved, Folders: String;
begin
  if (CurUninstallStep = usPostUninstall) and (not UninstallSilent) and DirExists(DataDir()) then
  begin
    Moved := MovedDataDir();
    Folders := DataDir();
    if Moved <> '' then
      Folders := Moved + #13#10 + Folders;
    if MsgBox(FmtMessage(CustomMessage('DeleteData'), [Folders]), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    begin
      if Moved <> '' then
        DelTree(Moved, True, True, True);
      DelTree(DataDir(), True, True, True);
    end;
  end;
end;
