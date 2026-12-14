# Keeps the laptop awake while plugged in, and makes closing the lid do nothing (on charger only).
# Battery settings are left alone. Run once in PowerShell:
#   powershell -ExecutionPolicy Bypass -File scripts\laptop_always_on.ps1

powercfg /change standby-timeout-ac 0      # never sleep on charger
powercfg /change hibernate-timeout-ac 0    # never hibernate on charger
powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0   # lid close = do nothing (on charger)
powercfg /setactive SCHEME_CURRENT
Write-Host "Done: on charger the laptop never sleeps and the lid does nothing."
Write-Host "Still do this by hand: Settings > Windows Update > Pause updates (cover your whole trip)."
