; iscc /DVERSAO=1.0.0 empacotar\instalador.iss   ->   dist\HiLo-Helper-Setup.exe
; O nome do arquivo não leva a versão: a página aponta para releases/latest/download/HiLo-Helper-Setup.exe
#ifndef VERSAO
  #error Informe a versao: /DVERSAO=x.y.z
#endif

[Setup]
AppId={{6E0B6C1B-7C39-4E0B-9C43-5B8F7A2D91E4}
AppName=HiLo Helper
AppVersion={#VERSAO}
AppPublisher=HiLo Helper
AppPublisherURL=https://github.com/nuccig/hilo-helper
DefaultDirName={autopf}\HiLo Helper
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
ShowLanguageDialog=auto
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
SetupIconFile=hilo.ico
UninstallDisplayIcon={app}\HiLo Helper.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
OutputDir=..\dist
OutputBaseFilename=HiLo-Helper-Setup

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"

[InstallDelete]
; a versão anterior pode ter bibliotecas que a nova não usa mais
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\HiLo Helper\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{autoprograms}\HiLo Helper"; Filename: "{app}\HiLo Helper.exe"
Name: "{autodesktop}\HiLo Helper"; Filename: "{app}\HiLo Helper.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\HiLo Helper.exe"; Description: "{cm:LaunchProgram,HiLo Helper}"; Flags: nowait postinstall skipifsilent
; atualização disparada pelo próprio app (/SILENT): abre de novo sozinho
Filename: "{app}\HiLo Helper.exe"; Flags: nowait skipifnotsilent

[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\HiLo Helper"
