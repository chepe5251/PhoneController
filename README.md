# PhoneController

Convierte un movil Android que no uses en un panel de control para tu PC con Windows.
Se conecta por **cable USB**, no necesita cuentas ni nube, y **no instala ningun ejecutable
propio**: el agente del PC es Python puro (biblioteca estandar + API de Windows con `ctypes`),
asi que **Smart App Control no lo bloquea**.

El panel es una app web que se instala en el movil desde Chrome y se abre a **pantalla completa**.

## Que hace

| Pagina | Contenido |
|---|---|
| **Inicio** | Reloj, fecha, medidores de CPU, RAM, GPU y disco con historial, clima, musica actual y resumen de Claude Code |
| **Control** | Lo que suena (caratula, progreso, anterior/play/siguiente), volumen, silencio de altavoz y microfono, **brillo de la pantalla** (portatil y monitores con DDC/CI), accesos directos configurables, macros, y suspender, reiniciar o apagar manteniendo pulsado |
| **Mando** | Touchpad (mover, clic, clic derecho con dos dedos, desplazar con dos dedos, mantener para arrastrar), teclado con dictado por voz, teclas especiales, **ver la pantalla del PC en directo y tocar para hacer clic ahi**, **modo presentacion** con cronometro, portapapeles compartido |
| **Sistema** | Uso por nucleo, frecuencia, red en tiempo real, procesos que mas consumen, GPU y VRAM, discos y su actividad. **Toca un proceso y el movil te avisa cuando termine** (una compilacion, una exportacion...) |
| **Claude** | Sesiones de Claude Code del PC: trabajando, usando una herramienta, posible espera de permiso o "te toca", con titulo, carpeta, rama y modelo. **Aprueba o deniega desde el movil los permisos que pide Claude Code**, viendo el comando o los cambios exactos. El movil vibra cuando una sesion te necesita |
| **Enfoque** | Temporizador pomodoro con vibracion y sonido, y **"Hoy en el PC"**: tiempo de uso por aplicacion |
| **Bandeja** | **Envia fotos y archivos del movil al PC** (o haz una foto y aparece en el PC) y **pasa archivos del PC al movil**. **Notas rapidas** dictadas que se guardan en un `.md` del PC |

Ademas:

- **Paginas de widgets**: hasta 5 paginas propias con hasta 24 widgets cada una, en una cuadricula de 6 x 3 en horizontal (2 columnas en vertical). Hay 36 widgets: relojes, medidores, red, procesos, discos, clima, musica, volumen por app, radio, accesos directos, Claude Code, uso de IA, permisos, GitHub, agenda, temporizador, notas, pantalla del PC y mas. Se editan en la configuracion del PC arrastrandolos en una vista previa, o se parte de una plantilla: Clasico, Desarrollo, Musica, Sistema, Botonera, Reloj de mesa, Concentracion o Minimo. Las paginas fijas (Control, Mando, Sistema...) se pueden ocultar u ordenar.
- **Uso de IA**: la cuota oficial de Codex (ventana de 5 horas y semanal, con la hora de reinicio), los tokens de Claude Code de las ultimas 5 horas y 7 dias, y las sesiones de Claude Code, Codex y WSL en una sola lista.
- **Alertas** con vibracion: CPU o memoria altas durante varios minutos, poco disco o bateria del PC baja.
- **GitHub** (opcional, con la CLI `gh`): PRs que esperan tu revision y el CI de tus PRs, con aviso cuando pasa o falla.
- **Volumen por aplicacion**: el mezclador de Windows en el movil (Chrome, Spotify, Discord, un juego...), con silencio por app.
- **Agenda**: los proximos eventos de tu calendario de Google, Outlook o cualquier enlace iCal (`.ics`), con eventos repetidos.
- **Radio**: emisoras de internet que suenan en el altavoz del movil; se buscan en el directorio abierto radio-browser.info.
- **Webhooks**: un acceso directo puede llamar a Home Assistant, IFTTT, n8n, Discord... y tus scripts del PC pueden mostrar avisos en el movil.
- **Reloj ambiente** cuando el PC esta bloqueado o sin usar: un reloj grande y tenue que se mueve para no marcar la pantalla.
- **Hacer sonar el movil** desde el PC para encontrarlo.
- **Espanol o ingles**: el panel y la configuracion siguen el idioma del movil, o el que elijas en la configuracion.
- Atenuacion nocturna, pequeno desplazamiento periodico del contenido para pantallas OLED, pantalla encendida mientras esta enchufado y reconexion automatica del cable (incluso si adb se queda colgado).

## Requisitos

- Windows 10 u 11.
- [Python](https://www.python.org/downloads/) 3.10 o superior. Se puede instalar con `winget install Python.Python.3.13`.
- [Android Platform Tools](https://developer.android.com/tools/releases/platform-tools) (adb). Se puede instalar con `winget install Google.PlatformTools`.
- Un movil Android con **Depuracion USB** activada (Ajustes > Acerca del telefono > tocar 7 veces "Numero de compilacion" > Opciones de desarrollador).

## Instalacion

1. Descarga o clona este repositorio.
2. Haz doble clic en **`install.cmd`**. Si lo descargaste como ZIP, Windows puede pedirte que confirmes antes de abrirlo: es el aviso normal para archivos descargados.

El instalador:

- copia la app a `%LOCALAPPDATA%\PhoneController\app`, sin necesidad de administrador;
- crea en el menu Inicio los accesos **PhoneController** y **PhoneController - Configuracion**;
- registra la tarea programada **PhoneController** (solo para tu usuario y sin administrador), que arranca el agente al iniciar sesion y **lo vuelve a arrancar en menos de 5 minutos si algo lo cierra**. Funciona tambien con bateria. Si no la quieres, ejecuta `install.cmd -NoAutostart`;
- arranca el agente y abre la configuracion en el navegador.

Si ejecutas el instalador desde una app empaquetada (por ejemplo, la terminal integrada de una app de
escritorio), Windows redirige `AppData` a una copia privada de esa app. El instalador lo detecta y se
vuelve a lanzar en tu sesion normal, para que la instalacion sea real.

Despues conecta el movil por USB y acepta el aviso **"Permitir depuracion USB"**. El panel se abre solo.

### Pantalla completa permanente

En el panel, pulsa **Instalar** (tarjeta "Pantalla completa" de Inicio), o en Chrome: menu ⋮ >
**Anadir a pantalla de inicio** > **Instalar**. Desde ese icono el panel se abre siempre sin barras.
Sin instalar, basta con tocar la pantalla una vez.

> **Xiaomi, Redmi y POCO:** activa tambien **Depuracion USB (ajustes de seguridad)** en Opciones de
> desarrollador. Sin ella el PC no puede encender la pantalla del movil (todo lo demas funciona).

## Permisos de Claude Code desde el movil

Cuando Claude Code va a pedir permiso (ejecutar un comando, editar un archivo, abrir una web...), el aviso
aparece en el movil a pantalla completa: ves el comando entero, o lo que se quita y lo que se pone en el
archivo, y eliges **Permitir**, **Denegar** (con un motivo opcional que le llega a Claude), **Permitir siempre
en esta sesion** (solo si Claude ofrece una regla, y nunca se guarda de forma permanente) o **Responder en el PC**.

Para activarlo, en **PhoneController - Configuracion** > *Permisos de Claude Code desde el movil*:

1. Pulsa **Conectar con Claude Code**. Se anaden tres hooks (`PermissionRequest`, `Notification` y `Stop`) a `~/.claude/settings.json`, despues de guardar una copia del archivo. Los hooks que ya tuvieras se conservan.
2. Activa **Aprobar desde el movil**.

Si el panel no esta a la vista, no respondes a tiempo o algo falla, el hook no devuelve ninguna decision,
y segun la documentacion de Claude Code aparece entonces su aviso normal en el PC. **El hook nunca aprueba
nada solo.** Mientras el movil muestra una peticion (hasta el tiempo de espera configurado), el aviso del
PC puede no aparecer. Si una peticion es demasiado larga para revisarla entera en el movil, solo se puede
denegar o responder en el PC. La ventana muestra tambien la carpeta y el modo de permisos de la sesion, y
el historial de la pagina Claude muestra cada decision y desde donde se tomo.

**Primera vez, recomendado:** conecta los hooks con **Aprobar desde el movil** todavia desactivado y provoca
un permiso inofensivo. Si aparece el aviso normal en el PC y el registro del agente dice "permiso de Claude
recibido", todo funciona; entonces activa la aprobacion desde el movil.

**Ten en cuenta:** el hook es de usuario, asi que se ejecuta en todos los procesos de Claude Code de este PC,
tambien en los automaticos o sin ventana (por ejemplo, agentes lanzados por otras herramientas). Si el movil
muestra una peticion de una carpeta o un modo que no reconoces, deniegala.

Con los hooks conectados, los avisos de "Claude termino" y "Claude te pregunta algo" son exactos e
inmediatos. Para desconectarlo, pulsa **Desconectar** o ejecuta `python -I launcher.pyw claude-hooks uninstall`.
El desinstalador tambien lo desconecta.

## Configuracion

Abre **PhoneController - Configuracion** desde el menu Inicio. Desde ahi puedes:

- Ver el estado del movil y abrir el panel en el.
- Editar los accesos directos: acciones integradas, webs o enlaces (`https:`, `ms-settings:`, `spotify:`...), programas, combinaciones de teclas o texto que se escribe. Cada uno se puede probar antes de guardarlo.
- Montar las paginas de widgets del panel, desde cero o con una plantilla, y elegir que paginas fijas se ven.
- Activar o desactivar el mando, la vista de pantalla, el portapapeles, el tiempo de uso, Claude Code, el uso de IA y los avisos.
- Elegir la ciudad para el clima (Open-Meteo, sin cuenta).
- Pegar el enlace iCal de tu calendario, elegir emisoras de radio y activar los avisos desde scripts.
- Elegir el idioma (automatico, espanol o ingles) y ajustar la atenuacion nocturna y el reloj.

La configuracion se guarda en `%APPDATA%\PhoneController\config.json` y los registros en
`%LOCALAPPDATA%\PhoneController\logs\agent.log`.

## Seguridad y privacidad

- **El servidor solo escucha en `127.0.0.1`.** El movil llega por el tunel USB de adb (`adb reverse`), asi que sin cable no hay acceso desde la red.
- Las paginas web que abras en el navegador del PC no pueden usarlo:
  - se comprueba la cabecera `Host`, lo que bloquea el *DNS rebinding*;
  - las peticiones que cambian algo deben venir del propio panel (`Origin` y `Sec-Fetch-Site`), ser JSON y llevar un token.
- **El panel no puede cambiar la configuracion.** Sus botones solo piden que se ejecute un acceso directo que ya existe, identificado por su id. Nunca envian rutas ni comandos.
- **La configuracion necesita acceso de administrador.** Solo se consigue desde el propio PC, con el acceso del menu Inicio, que genera un codigo de un solo uso.
- **El mando da control total del PC.** Con el touchpad y el teclado activados, el movil equivale a un raton y un teclado conectados al PC: quien lo tenga desbloqueado y enchufado puede hacer lo mismo que tu sentado delante, incluido abrir programas y ejecutar ordenes. Si no lo quieres, desactiva **Mando** en la configuracion; el resto del panel sigue funcionando.
- **Claude Code:** se lee solo el final de los archivos de sesion para saber su estado. Nunca se leen ni se envian los mensajes de la conversacion, y no se usan credenciales. Los avisos de los hooks llevan solo el tipo de aviso y el titulo de la sesion.
- **Permisos de Claude Code:** estan desactivados por defecto y solo se activan desde la configuracion del PC. Con ellos activos, quien tenga el movil desbloqueado y enchufado puede aprobar acciones de Claude Code, aunque el **Mando** este desactivado. Para aprobar se muestra lo que Claude quiere hacer (comando, archivo y cambios). El hook tiene su propio token: el panel no puede hacerse pasar por Claude Code, y el hook no puede decidir.
- **Uso de IA:** se leen los archivos de sesion de Codex (`~/.codex/sessions`) y las transcripciones de Claude Code de este PC solo para sacar los limites, el estado y los contadores de tokens. El contenido de los mensajes no se guarda ni se envia, y no se usan credenciales. De WSL solo se pregunta que distribuciones estan en marcha, sin arrancar ninguna.
- **Tiempo de uso:** se guarda solo el nombre del programa activo, en `%LOCALAPPDATA%\PhoneController\usage`, y los archivos se borran a los 14 dias.
- **Bandeja:** los archivos del movil van a `Descargas\PhoneController` y las notas a `Documentos\PhoneController\notas.md`. Los nombres se limpian para que no puedan salir de esa carpeta, y las descargas al movil se sirven siempre como adjunto (nunca se abren dentro del panel). Desde el movil se puede *mostrar* un archivo en el Explorador del PC, pero nunca ejecutarlo.
- **Suspender, reiniciar y apagar** exigen mantener pulsado el boton, y el agente rechaza la orden si no llega confirmada. Reiniciar y apagar dan 10 segundos de margen; tienes "Cancelar apagado".
- **Conexiones salientes:** el clima (Open-Meteo), solo si eliges una ciudad; GitHub mediante tu `gh`, solo si activas esa funcion; tu calendario, solo si pegas su enlace (cada 15 minutos); radio-browser.info, solo cuando buscas emisoras en la configuracion; y las URL de tus accesos de tipo Webhook, solo cuando los pulsas. Las emisoras de radio las descarga el movil, no el PC. No hay telemetria ni comprobacion de actualizaciones.
- **Agenda:** el enlace del calendario (que en Google y Outlook lleva un secreto) nunca sale del PC; el movil solo recibe los eventos de los proximos dias.
- **Webhooks:** el movil solo ve el nombre y el icono del acceso, nunca su URL ni su cuerpo. Los avisos de entrada (`POST /api/notify`) estan desactivados por defecto, solo se aceptan desde este PC y usan un token propio que no sirve para nada mas; se puede regenerar desde la configuracion.

## Uso avanzado

```powershell
python -I launcher.pyw run          # arrancar el agente (con consola, para depurar: -v)
python -I launcher.pyw settings     # abrir la configuracion
python -I launcher.pyw status       # estado del agente y del movil
python -I launcher.pyw open-phone   # abrir el panel en el movil
python -I launcher.pyw stop         # detener el agente (el vigilante no lo reanuda hasta que lo arranques tu)
python -I launcher.pyw claude-hooks status|install|uninstall   # conexion con Claude Code
python -I launcher.pyw ring         # hacer sonar el movil
```

### Macros

Un acceso de tipo **Macro** ejecuta varios pasos, uno por linea:

```
keys win+r
wait 300
text notepad
keys enter
```

Pasos disponibles:

- `keys` (combinacion de teclas);
- `text` (escribe texto);
- `wait` (milisegundos, 10-10000);
- `app` (programa; los argumentos van tras `|`);
- `url`;
- `builtin` (una accion integrada, salvo suspender, reiniciar o apagar).

Una macro admite hasta 40 pasos, y sus esperas pueden sumar como mucho 60 segundos.

### Avisos desde scripts

Con **Avisos desde scripts** activado en la configuracion (donde tambien se ve el token), cualquier
script o tarea programada del PC puede mostrar un aviso en el movil:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8790/api/notify `
  -Headers @{ "X-PC-Token" = "<token de avisos>" } -ContentType "application/json" `
  -Body '{"title": "Copia terminada", "message": "Todo correcto", "level": "success"}'
```

`title` es obligatorio (hasta 80 caracteres), `message` admite hasta 300 y `level` puede ser `info`,
`success`, `warning` o `danger`. Como mucho 20 avisos por minuto.

Enlaces directos a una pagina del panel: `http://127.0.0.1:8790/?p=2` abre Mando. Los numeros van
de 0 a 5: Inicio, Control, Mando, Sistema, Claude y Enfoque.

## Desinstalar

Ejecuta **`uninstall.cmd`**. Opciones:

- `-Purge` borra tambien la configuracion y los datos.
- `-Phone` quita el tunel USB del movil y devuelve su pantalla al comportamiento normal.

## Desarrollo

```powershell
python -m unittest discover -s tests -v
```

Estructura:

- `phonecontroller/` contiene el agente:
  - `server.py`: HTTP;
  - `security.py`;
  - `system.py` y `pdh.py`: monitor del sistema;
  - `audio.py`: volumen por COM;
  - `media.py` con `helpers/nowplaying.ps1`: lo que suena;
  - `remote.py`, `screen.py` y `clipboard.py`: mando;
  - `claude.py`, `approvals.py`, `claude_setup.py` y `helpers/claude_hook.py`: Claude Code y sus permisos;
  - `aiusage.py`: cuota de Codex, tokens de Claude Code y sesiones de Codex y WSL;
  - `appvolume.py`: volumen por aplicacion; `brightness.py`: brillo;
  - `calendar_ics.py`, `radio.py`, `weather.py`, `github.py`, `usage.py`, `alerts.py`, `files.py`;
  - `widgets.py`: catalogo de widgets y plantillas;
  - `adb.py`: puente USB;
  - `actions.py`, `catalog.py`, `config.py`.
- `web/` contiene el panel (`index.html`, `app.js`, `widgets.js`, `app.css`, `icons.js`, `sw.js`) y la configuracion (`settings.*`).
- Idiomas: los textos se escriben en espanol; `web/i18n.js` los traduce con el diccionario de `web/lang-en.js` (clave: el texto en espanol; `patterns` para mensajes con datos). `tests/test_i18n.py` falla si un texto nuevo no tiene traduccion. Los datos del usuario (titulos, nombres de archivos, eventos) van dentro de `translate="no"` para que no se traduzcan.
- `tests/` contiene las pruebas con `unittest`.

Licencia MIT.
