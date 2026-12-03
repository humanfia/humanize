; The installer's own steps, around Tauri's: Humanize Desktop goes in the Start menu alone, and on
; the desktop only where whoever installs it asks.

; The finish page offers a desktop shortcut, unticked.
!define MUI_FINISHPAGE_SHOWREADME_NOTCHECKED

; A silent or passive install, which has no finish page, makes one regardless: taken back, unless
; this is an update keeping the one asked for before.
!macro NSIS_HOOK_POSTINSTALL
  ; An update keeps the shortcuts it finds, which an app of 0.3 made under its identifier of
  ; then: each is told this one's, which its toasts are sent under.
  ${If} $UpdateMode = 1
    ${If} ${FileExists} "$SMPROGRAMS\${PRODUCTNAME}.lnk"
      !insertmacro SetLnkAppUserModelId "$SMPROGRAMS\${PRODUCTNAME}.lnk"
    ${EndIf}
    ${If} ${FileExists} "$DESKTOP\${PRODUCTNAME}.lnk"
      !insertmacro SetLnkAppUserModelId "$DESKTOP\${PRODUCTNAME}.lnk"
    ${EndIf}
  ${EndIf}
  ${If} $UpdateMode <> 1
    ${If} $PassiveMode = 1
    ${OrIf} ${Silent}
      Delete "$DESKTOP\${PRODUCTNAME}.lnk"
    ${EndIf}
  ${EndIf}
!macroend

; The logo the app keeps for its toasts goes with it, unless this is an update.
!macro NSIS_HOOK_POSTUNINSTALL
  ${If} $UpdateMode <> 1
    Delete "$%ProgramData%\${BUNDLEID}\logo.png"
    RMDir "$%ProgramData%\${BUNDLEID}"
  ${EndIf}
!macroend
