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
| **Control** | Lo que suena (caratula, progreso, anterior/play/siguiente), volumen, silencio de altavoz y microfono, accesos directos configurables |
| **Mando** | Touchpad (mover, clic, clic derecho con dos dedos, desplazar con dos dedos, mantener para arrastrar), teclado con dictado por voz, teclas especiales, **ver la pantalla del PC en directo y tocar para hacer clic ahi**, portapapeles compartido |
| **Sistema** | Uso por nucleo, frecuencia, red en tiempo real, procesos que mas consumen, GPU y VRAM, discos y su actividad |
| **Claude** | Sesiones de Claude Code del PC: trabajando, usando una herramienta, posible espera de permiso o "te toca", con titulo, carpeta, rama y modelo. **Aprueba o deniega desde el movil los permisos que pide Claude Code**, viendo el comando o los cambios exactos. El movil vibra cuando una sesion te necesita |
| **Enfoque** | Temporizador pomodoro con vibracion y sonido, y **"Hoy en el PC"**: tiempo de uso por aplicacion |

Ademas: atenuacion nocturna, pequeno desplazamiento periodico del contenido para evitar marcas
en pantallas OLED, pantalla siempre encendida mientras esta enchufado, y reconexion automatica
cuando desconectas y vuelves a conectar el cable.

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
- hace que arranque al iniciar sesion. Si no lo quieres, ejecuta `install.cmd -NoAutostart`;
- arranca el agente y abre la configuracion en el navegador.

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

Si el panel no esta a la vista, no respondes a tiempo o algo falla, aparece el aviso normal de Claude Code
en el PC. **Nunca se aprueba nada solo.** Si una peticion es demasiado larga para revisarla entera en el
movil, solo se puede denegar o responder en el PC. El historial de la pagina Claude muestra cada decision y
desde donde se tomo.

Con los hooks conectados, los avisos de "Claude termino" y "Claude te pregunta algo" son exactos e
inmediatos. Para desconectarlo, pulsa **Desconectar** o ejecuta `python -I launcher.pyw claude-hooks uninstall`.
El desinstalador tambien lo desconecta.

## Configuracion

Abre **PhoneController - Configuracion** desde el menu Inicio. Desde ahi puedes:

- Ver el estado del movil y abrir el panel en el.
- Editar los accesos directos: acciones integradas, webs o enlaces (`https:`, `ms-settings:`, `spotify:`...), programas, combinaciones de teclas o texto que se escribe. Cada uno se puede probar antes de guardarlo.
- Activar o desactivar el mando, la vista de pantalla, el portapapeles, el tiempo de uso, Claude Code y sus avisos.
- Elegir la ciudad para el clima (Open-Meteo, sin cuenta).
- Ajustar la atenuacion nocturna y el reloj.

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
- **Tiempo de uso:** se guarda solo el nombre del programa activo, en `%LOCALAPPDATA%\PhoneController\usage`, y los archivos se borran a los 14 dias.
- **Conexiones salientes:** solo el clima (Open-Meteo), si eliges una ciudad. No hay telemetria ni comprobacion de actualizaciones.

## Uso avanzado

```powershell
python -I launcher.pyw run          # arrancar el agente (con consola, para depurar: -v)
python -I launcher.pyw settings     # abrir la configuracion
python -I launcher.pyw status       # estado del agente y del movil
python -I launcher.pyw open-phone   # abrir el panel en el movil
python -I launcher.pyw stop         # detener el agente
python -I launcher.pyw claude-hooks status|install|uninstall   # conexion con Claude Code
```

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
  - `claude.py`, `usage.py`, `weather.py`;
  - `adb.py`: puente USB;
  - `actions.py`, `config.py`.
- `web/` contiene el panel (`index.html`, `app.js`, `app.css`, `icons.js`, `sw.js`) y la configuracion (`settings.*`).
- `tests/` contiene las pruebas con `unittest`.

Licencia MIT.
