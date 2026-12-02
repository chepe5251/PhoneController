"""Catalogo de acciones integradas e iconos. Sin dependencias de Windows."""

# id -> (etiqueta, icono)
BUILTIN_ACTIONS = {
    "media_play_pause": ("Play / Pausa", "play"),
    "media_next": ("Siguiente", "next"),
    "media_prev": ("Anterior", "prev"),
    "volume_up": ("Subir volumen", "volume-up"),
    "volume_down": ("Bajar volumen", "volume-down"),
    "volume_mute": ("Silenciar", "volume-x"),
    "mic_toggle": ("Micro on/off", "mic"),
    "lock": ("Bloquear PC", "lock"),
    "display_off": ("Apagar pantalla", "moon"),
    "show_desktop": ("Escritorio", "desktop"),
    "task_manager": ("Administrador de tareas", "activity"),
    "screenshot": ("Recorte", "screenshot"),
    "explorer": ("Explorador", "folder"),
    "windows_settings": ("Configuracion", "settings"),
    "sleep": ("Suspender", "moon"),
    "restart": ("Reiniciar", "refresh"),
    "shutdown": ("Apagar", "power"),
    "cancel_shutdown": ("Cancelar apagado", "x"),
}

# Acciones que el movil solo ejecuta tras mantener el boton pulsado
CONFIRM_BUILTINS = ("sleep", "restart", "shutdown")

SHORTCUT_TYPES = ("builtin", "url", "app", "keys", "text", "macro", "webhook")
MACRO_STEPS = ("keys", "text", "wait", "app", "url", "builtin")

# Deben coincidir con los iconos definidos en web/icons.js
ICONS = (
    "app", "activity", "bell", "bolt", "calc", "camera", "chat", "clipboard",
    "cloud", "code", "cpu", "desktop", "file", "folder", "game", "globe",
    "heart", "home", "keyboard", "link", "lock", "mail", "mic", "mic-off",
    "moon", "music", "next", "pause", "play", "power", "prev", "refresh",
    "screenshot", "search", "settings", "star", "sun", "terminal", "video",
    "volume", "volume-down", "volume-up", "volume-x", "x", "calendar", "radio", "sliders",
)

# Esquemas de URL que nunca se abren desde un acceso directo
BLOCKED_URL_SCHEMES = ("file", "javascript", "vbscript", "data", "ms-msdt", "search-ms")
