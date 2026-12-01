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
| **Claude** | Sesiones de Claude Code del PC: trabajando, usando una herramienta, posible espera de permiso o "te toca", con titulo, carpeta, rama y modelo. **El movil vibra cuando una sesion te necesita** |
| **Enfoque** | Temporizador pomodoro con vibracion y sonido, y **"Hoy en el PC"**: tiempo de uso por aplicacion |

Ademas: atenuacion nocturna, pequeno desplazamiento periodico del contenido para evitar marcas
en pantallas OLED, pantalla siempre encendida mientras esta enchufado, y reconexion automatica
cuando desconectas y vuelves a conectar el cable.

### Lo que no tiene PhoneBox

- Mando completo: touchpad, teclado y dictado.
- Ver la pantalla del PC desde el movil y hacer clic tocando la imagen.
- Portapapeles compartido en los dos sentidos.
- Tiempo de uso por aplicacion, que se guarda solo en el PC.
- Avisos por vibracion cuando Claude Code termina o necesita permiso.
- Funciona con Smart App Control activado, porque no hay binarios sin firmar.

## Requisitos

- Windows 10 u 11.
- [Python](https://www.python.org/downloads/) 3.10 o superior. Se puede instalar con `winget install Python.Python.3.13`.
- [Android Platform Tools](https://developer.android.com/tools/releases/platform-tools) (adb). Se puede instalar con `winget install Google.PlatformTools`.
- Un movil Android con **Depuracion USB** activada (Ajustes > Acerca del telefono > tocar 7 veces "Numero de compilacion" > Opciones de desarrollador).

## Instalacion

1. Descarga o clona este repositorio.
2. Haz doble clic en **`install.cmd`**.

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
- **El panel no puede cambiar la configuracion ni ejecutar comandos.** Solo puede pedir que se ejecute un acceso directo que ya existe, identificado por su id.
- **La configuracion necesita acceso de administrador.** Solo se consigue desde el propio PC, con el acceso del menu Inicio, que genera un codigo de un solo uso.
- **El mando** (touchpad y teclado) equivale a tener un teclado conectado: quien tenga el movil desbloqueado y enchufado puede controlar el PC. Se puede desactivar en la configuracion. El teclado remoto solo acepta texto y una lista cerrada de teclas especiales; por ejemplo, no permite `Win+R`.
- **Claude Code:** se lee solo el final de los archivos de sesion para saber su estado. Nunca se leen ni se envian los mensajes, y no se usan credenciales.
- **Tiempo de uso:** se guarda solo el nombre del programa activo, en `%LOCALAPPDATA%\PhoneController\usage`, y los archivos se borran a los 14 dias.
- **Conexiones salientes:** solo el clima (Open-Meteo), si eliges una ciudad. No hay telemetria ni comprobacion de actualizaciones.

## Uso avanzado

```powershell
python -I launcher.pyw run          # arrancar el agente (con consola, para depurar: -v)
python -I launcher.pyw settings     # abrir la configuracion
python -I launcher.pyw status       # estado del agente y del movil
python -I launcher.pyw open-phone   # abrir el panel en el movil
python -I launcher.pyw stop         # detener el agente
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
