; Yuna's uninstaller additions (electron-builder NSIS). Nothing here runs during an update: an update installs over the
; old version and keeps everything (settings, saved data, Docker images).
;
; On a real uninstall the owner chooses, in two separate questions (both default to No):
;   1. remove Yuna's background services from Docker (its containers and the yuna-agent / yuna-stt images);
;   2. delete Yuna's saved data: the encrypted memory, reminders and activity (Docker volume yuna_yuna-data) and the
;      settings folder %APPDATA%\Yuna (settings file with the local secrets, logs, the Yuna browser's own profile).
; Docker Desktop, Ollama and downloaded models are separate programs and are never removed here.

!macro customInit
  ; A running Yuna quits cleanly first (stops the Ollama and services she started, closes the Yuna browser she opened).
  nsExec::Exec '"$LOCALAPPDATA\Programs\Yuna\Yuna.exe" --quit'
!macroend

!macro customUnInit
  nsExec::Exec '"$INSTDIR\Yuna.exe" --quit'
  Sleep 3000
!macroend

!macro customUnInstall
  ${ifNot} ${isUpdated}
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Also remove Yuna's background services from Docker (its containers and images)?$\r$\n$\r$\nDocker Desktop, Ollama and your downloaded models stay installed." /SD IDNO IDNO yuna_keep_services
      nsExec::Exec 'docker compose -p yuna down --rmi all'
    yuna_keep_services:
    MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 "Also delete Yuna's saved data and settings?$\r$\n$\r$\nThis permanently removes Yuna's memory, reminders, activity history and settings (including the Yuna browser's profile). It can't be undone." /SD IDNO IDNO yuna_keep_data
      nsExec::Exec 'docker compose -p yuna down'
      nsExec::Exec 'docker volume rm yuna_yuna-data'
      RMDir /r "$APPDATA\Yuna"
    yuna_keep_data:
  ${endIf}
!macroend
