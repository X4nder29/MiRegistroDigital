; Inno Setup script para MiRegistroDigital
; Genera un instalador .exe con acceso directo y desinstalador.
;
; Requisitos:
;   1. Ejecutar installer\build.bat primero para generar dist\MiRegistroDigital\
;   2. Compilar con Inno Setup: iscc installer\setup.iss
;      La versión se pasa desde el guion de publicación con /DMyAppVersion=x.y.z
;      (aquí solo hay un valor por defecto para compilar a mano).

#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#define MyAppName "MiRegistroDigital"
#define MyAppPublisher "MiRegistroDigital"
#define MyAppURL ""
#define MyAppExeName "MiRegistroDigital.exe"

[Setup]
; AppId FIJO para siempre: así cada versión reemplaza a la anterior en vez de
; dejar varias entradas en «Agregar o quitar programas». No cambiar nunca.
AppId={{B8E7A3F2-4C1D-4E9A-9F6B-2A5D8C3E1F7A}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
OutputDir=..\dist
OutputBaseFilename=MiRegistroDigital-{#MyAppVersion}-instalador
Compression=lzma2
SolidCompression=yes
DisableProgramGroupPage=yes
DisableWelcomePage=no
UninstallDisplayIcon={app}\{#MyAppExeName}
; Sin administrador: sin UAC en cada auto-actualización. {autopf} se resuelve a
; la carpeta de programas del usuario. El usuario puede elevar desde el diálogo
; si quiere instalar para toda la máquina.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
; Sin esto, reemplazar el .exe en uso durante una actualización falla.
CloseApplications=yes
; El Restart Manager solo reabriría procesos registrados con
; RegisterApplicationRestart; dejarlo en no evita dos instancias (la reapertura
; la hace el [Run] skipifnotsilent de abajo).
RestartApplications=no

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Files]
Source: "..\dist\MiRegistroDigital\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"

[Run]
; Instalación interactiva: casilla «Abrir» al final.
Filename: "{app}\{#MyAppExeName}"; Description: "Ejecutar {#MyAppName}"; Flags: postinstall nowait skipifsilent
; Actualización desde la app (silenciosa, /VERYSILENT): la reabre.
Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Flags: nowait skipifnotsilent

[UninstallRun]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--uninstall"
