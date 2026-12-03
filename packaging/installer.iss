; Inno Setup script - turns the PyInstaller folder into "yt-dlp-GUI-Setup.exe".
; Installs per user (no admin password needed). Built by packaging/build.py when Inno Setup is installed.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F3C2B1A-8E4D-4C7B-9A12-5D0E7F1B3C9A}
AppName=yt-dlp GUI
AppVersion={#AppVersion}
AppPublisher=yt-dlp GUI
DefaultDirName={localappdata}\Programs\yt-dlp GUI
DefaultGroupName=yt-dlp GUI
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=yt-dlp-GUI-Setup
SetupIconFile=build\icon.ico
UninstallDisplayIcon={app}\yt-dlp GUI.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\yt-dlp GUI\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\yt-dlp GUI"; Filename: "{app}\yt-dlp GUI.exe"
Name: "{userdesktop}\yt-dlp GUI"; Filename: "{app}\yt-dlp GUI.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\yt-dlp GUI.exe"; Description: "Start yt-dlp GUI"; Flags: nowait postinstall skipifsilent
