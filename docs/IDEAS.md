# Ideas para PhoneController

Lista viva de ideas para un panel de control en un movil viejo. Marcadas con ✓ las que ya estan hechas.

## Claude Code y desarrollo
- ✓ Aprobar o denegar permisos de Claude Code desde el movil, viendo el comando o el diff exacto.
- ✓ Avisos exactos de "Claude termino" y "Claude te pregunta algo" (hooks `Stop` y `Notification`).
- ✓ Estado de cada sesion (trabajando, usando una herramienta, te toca), con titulo, rama y modelo.
- ✓ GitHub: PRs que esperan tu revision y CI de tus PRs, con aviso cuando pasa o falla.
- ✓ "Avisame cuando termine este proceso" (compilaciones, exportaciones, descargas largas).
- Cola de mensajes para Claude: dictar en el movil una instruccion que se escribe en la sesion activa al terminar el turno.
- Resumen del dia: sesiones, comandos aprobados y tiempo en el editor, al final de la jornada.
- Boton "parar a Claude" (Esc en la ventana de la sesion) para cuando se va por mal camino.
- Contador de cuota de uso, solo si un dia Claude Code ofrece un comando oficial que no exija leer credenciales.

## Control del PC
- ✓ Touchpad, teclado con dictado y vista de pantalla con toque para clic.
- ✓ Modo presentacion con cronometro.
- ✓ Brillo de la pantalla (WMI y DDC/CI).
- ✓ Macros de varios pasos.
- ✓ Suspender, reiniciar o apagar manteniendo pulsado.
- Mezclador de volumen por aplicacion (IAudioSessionManager2).
- Cambiar la salida de audio (altavoces, auriculares) y el plan de energia.
- Perfiles por aplicacion: los accesos cambian solos segun la ventana activa (Photoshop, OBS, VS Code...).
- Atajos de OBS por WebSocket (escena, grabar, silenciar).

## Archivos y portapapeles
- ✓ Bandeja: fotos y archivos del movil al PC, y del PC al movil.
- ✓ Portapapeles compartido de texto y notas rapidas en Markdown.
- Portapapeles de imagenes (captura en el PC, pegarla en el movil y al reves).
- "Enviar al movil" desde el menu contextual del Explorador.

## Ambiente y bienestar
- ✓ Reloj ambiente cuando el PC esta bloqueado o sin usar.
- ✓ Pomodoro y tiempo de uso por aplicacion.
- ✓ Atenuacion nocturna y proteccion para pantallas OLED.
- Recordatorio de pausa activa tras X minutos seguidos frente al PC.
- Luz de "ocupado" (pantalla roja) durante una llamada, detectando el microfono en uso.
- Calendario (ICS) con la proxima reunion y cuenta atras.

## Conexion
- ✓ USB con adb, reconexion automatica y autorrecuperacion del servidor adb.
- Modo sin cable por Wi-Fi o Tailscale con emparejamiento por QR y TLS fijado.
- Varios PCs en el mismo movil (pestanas por equipo).
- App Android nativa (WebView) para encender la pantalla sin depender de los ajustes de Xiaomi.
