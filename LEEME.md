# Banco IBIS-IP y APC_simulator

Dos aplicaciones de escritorio, en español, para probar un dispositivo IBIS-IP / VDV 301 en Windows.

- **Banco IBIS-IP** es el cliente. Descubre servicios, lee, se suscribe y ordena el conteo. No se anuncia como contador de pasajeros.
- **APC_simulator** es el dispositivo de conteo de pruebas. Anuncia `PassengerCountingService` y contesta en el puerto 8080.

El diseño inicial del banco está en `docs/2026-12-01-ibis-ip-testbench-design.md`. Este archivo describe el comportamiento que hay que usar. Donde los dos discrepen, manda este archivo.

## Qué hace falta

- Windows.
- Python 3.11 o superior.
- Los esquemas XSD, si se quiere validar el XML del banco. No van en este paquete. La carpeta de partida es `C:\Users\David\Documents\itxpt-vdv\VDV301-VDV-301-2.3`. Hacen falta, en esa misma carpeta, los `include` de `common` y `Enumerations`:
  - `IBIS-IP_PassengerCountingService_V2.1.xsd`
  - `IBIS-IP_DoorStateService_V2.1.xsd`
  - `IBIS-IP_DeviceManagementService_V2.2.xsd`
- El núcleo de conteo, solo si el simulador debe hablar con un sensor real. Escucha en TCP `127.0.0.1:90`. Sin núcleo, el simulador sigue contestando HTTP con los valores de la ventana.

No hace falta copiar los XSD al proyecto. El banco los lee de la carpeta que se indique en Ajustes.

## Instalación

Desde la carpeta de este paquete:

```
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Arranque:

```
.\.venv\Scripts\ibis-bench.exe
.\.venv\Scripts\APC_simulator.exe
```

La ventana del banco se titula **Banco IBIS-IP**. La del simulador, **APC_simulator**. No abras un segundo banco: el puerto de suscripción es el 8765.

Pruebas:

```
.\.venv\Scripts\python.exe -m pytest
```

## Banco IBIS-IP

Cliente HTTP y navegador DNS-SD.

Descubre estos tipos:

- `_ibisip_http._tcp.local.`
- `_ibisip_http._udp.local.`
- `_ibisip_udp._udp.local.`

Solo `_ibisip_http._tcp` con una IPv4 admite HTTP. Los otros tipos se listan con su TXT. La lista de IP muestra únicamente interfaces en las que se ha visto un servicio IBIS. Esa IP es la del oyente de suscripciones, no un filtro de la búsqueda.

Servicios reconocidos: `DeviceManagementService`, `PassengerCountingService`, `DoorStateService`.

La URL es `http://{ipv4}:{puerto}/{path}/{operación}` si el TXT trae `path`. Si no, es `http://{ipv4}:{puerto}/{servicio}/{operación}`. Así el laboratorio queda en `/PassengerCountingService/GetAllData` y un IRMA con `path=apc` queda en `/apc/{operación}`.

Métodos del conteo:

| Operación | Método |
|---|---|
| GetAllData | GET, sin cuerpo |
| RetrieveSpecificDoorData | POST |
| StartCounting | POST |
| StopCounting | POST |
| SetCounterData | POST |
| Resto, incluidas las suscripciones | POST |

El editor muestra método, URL y cuerpo, y envía exactamente eso. Las peticiones no llevan espacio de nombres XML. El banco lee las respuestas por nombre local, así que acepta el `xmlns` que pone el laboratorio.

La suscripción escucha en la IP elegida, puerto 8765. Si ese puerto no se puede abrir, la suscripción queda desactivada. Al cerrar, el banco envía la baja y cierra el oyente.

**Anunciar TimeService** publica `TimeService._ibisip_udp._udp.local.` en el puerto UDP 123, con TXT `ver=2.1`, `sntp-server` igual a la IP elegida y `timezone=UTC+1`. En Windows el servicio Horario de Windows (`w32time`) suele ocupar el puerto 123. El banco intenta pararlo. Si Windows lo niega, hay que volver a abrir el banco como administrador. El botón **Solicitudes SNTP** muestra las tramas recibidas y las respuestas, con las direcciones IP.

**Emitir GNSS** envía la posición por UDP multicast a `224.85.85.85:6004`, que es lo que escucha `GnssListenerTask` de transitIBISInterface. Sale por la IP elegida en la lista, con TTL 1. Cada intervalo manda un datagrama con este XML, sin espacio de nombres:

```
<GNSSLocationService.Data>
  <latitude><Degree><Value>52.37670</Value></Degree><Direction><Value>N</Value></Direction></latitude>
  <longitude><Degree><Value>9.74100</Value></Degree><Direction><Value>E</Value></Direction></longitude>
  <NumberOfSatellites><Value>7</Value></NumberOfSatellites>
  <SignalQuality>GPS</SignalQuality>
  <SpeedOverGround><Value>0</Value></SpeedOverGround>
  <GNSSType>GPS</GNSSType>
  <GNSSCoordinateSystem>WGS84</GNSSCoordinateSystem>
</GNSSLocationService.Data>
```

**Posición GNSS** fija latitud y longitud en grados decimales, velocidad en km/h y rumbo en grados (los dos enteros), satélites, intervalo, grupo y puerto. La posición de partida es Hannover Hbf. Con velocidad mayor que 0 la posición avanza en cada envío según el rumbo. `SpeedOverGround` lleva la velocidad tal como se escribe. **Velocidad GNSS (km/h)**, debajo de la casilla, cambia la velocidad al momento: la emisión sigue desde la posición actual, sin reiniciarse, y el valor se guarda también en Posición GNSS. La barra de estado muestra la posición actual y los datagramas enviados. Cambiar la interfaz o aceptar el diálogo reinicia la emisión desde la posición del diálogo.

Los ajustes se guardan con QSettings, organización y aplicación `ibis-bench`: última interfaz, carpeta de esquemas, puerto de escucha, tiempo de espera HTTP y los valores de Posición GNSS. El tiempo de espera de partida es 5 segundos. La validación XSD es un aviso: el XML se muestra aunque el esquema lo rechace.

## APC_simulator

Publica y contesta como el contador de pruebas.

**Publicar PassengerCountingService** anuncia `PassengerCountingService._ibisip_http._tcp.local.`, puerto 8080, TXT `version=2.1`, nombre de equipo `APC-1.local.` salvo que se cambie. El registro mDNS usa el modo no estricto porque el tipo lleva un guion bajo.

**Buscar TimeService y sincronizar** busca `_ibisip_udp._udp.local.` y solo acepta un nombre que contenga `TimeService`. Si el TXT trae `sntp-server` (la clave de VDV 301-2-10), usa esa dirección. Por compatibilidad también acepta `sntp-host`; si vienen las dos, gana `sntp-server`. Si no, usa la IPv4 y el puerto del anuncio. Muestra la hora UTC recibida. No cambia el reloj de Windows y no llama al núcleo de conteo.

El puerto 8080 contesta estas rutas:

| Ruta | Método | Respuesta |
|---|---|---|
| `/PassengerCountingService/GetAllData` | GET | Conteo publicado en la ventana |
| `/PassengerCountingService/RetrieveSpecificDoorData` | POST | La puerta pedida en el XML y el conteo de la ventana |
| `/PassengerCountingService/StartCounting` | POST | `DataAccepted` y, después, órdenes al núcleo |
| `/PassengerCountingService/StopCounting` | POST | `DataAccepted` y, después, orden de parada al núcleo |
| `/PassengerCountingService/SetCounterData` | POST | `DataAccepted`. Si se acepta, copia puerta, clase y conteos de la petición a la ventana |
| Cualquier otra | | 404 |

`GetAllData` enviado por POST responde 404.

El grupo **Respuesta del puerto 8080** fija puerta, clase, entradas, salidas, calidad, apertura, operación y si se aceptan los datos. Si **Aceptar datos** está desmarcado, el texto de al lado sale en `ErrorInformation`. **Leer conteo del núcleo al pedir una puerta** hace que `RetrieveSpecificDoorData` tome entradas y salidas del núcleo. Si está desmarcado, usa los números de la ventana.

El registro muestra la petición, el XML de respuesta y la nota del núcleo. `RetrieveSpecificDoorData` guarda `PassengerCountingService_AAAA-MM-DD_HH-MM-SS.txt` en el directorio de trabajo.

Al arrancar, el simulador pregunta el modo de puerta al núcleo. Si responde automático, lo pasa a manual. Si el núcleo no está, lo anota una vez y el HTTP sigue.

Órdenes al núcleo, TCP `127.0.0.1:90`, texto ASCII terminado en salto de línea y byte nulo:

| Momento | Orden |
|---|---|
| Arranque | `get command=00001V0000` y `get command=00011READ_DRMODE0000` |
| Modo automático | `get command=00012DRMODEManual0000` |
| StartCounting | `get command=00001C0000` y `get command=00001I0000` |
| StopCounting | `get command=00001E0000` |
| RetrieveSpecificDoorData, solo con la casilla del núcleo | `get command=00002JN0000` |

`SetCounterData` no llama al núcleo. La sincronización de hora tampoco. Este paquete no sube nada por SFTP.

## Una parada

1. El cliente envía `POST StartCounting` con la lista de puertas. El simulador acepta y luego inicia y pone a cero el núcleo.
2. Con la puerta abierta el núcleo acumula entradas y salidas. El servicio no lo consulta en ese tramo.
3. El cliente envía `POST StopCounting`. El simulador acepta y manda parar al núcleo.
4. El cliente envía `POST RetrieveSpecificDoorData` con el `DoorID`. El simulador contesta el XML de esa puerta. Si la casilla del núcleo está marcada, las entradas y salidas salen de la lectura `JN`: el adulto del XML es el total global menos los niños.

`GetAllData` es una lectura de estado y no llama al núcleo. `SetCounterData` cambia el conteo que publicará la siguiente lectura.

## Esquemas

`PassengerCountingService` V2.1 incluye `IBIS-IP_common_V1.0.xsd` y `IBIS-IP_Enumerations_V1.0.xsd`. Las peticiones del banco no llevan espacio de nombres y validan contra ese esquema.

Las respuestas del simulador copian el `xmlns="http://www.w3.org/2001/XMLSchema"` del servidor de laboratorio. La estructura es la del esquema, pero un validador estricto las rechaza por ese espacio de nombres. El banco las lee igual, porque ignora el espacio de nombres.

`DoorID`, `In`, `Out`, `TimeStamp` y `DataAccepted` llevan un hijo `Value`. `ObjectClass` y `CountQuality` son el texto de la enumeración. `OpenState` y `OperationState` van dentro de `State`.

## Qué no entra en este paquete

- El núcleo de conteo y su protocolo, más allá de las órdenes de la tabla.
- La subida SFTP del servidor de laboratorio.
- Los PDF y los XSD de VDV 301.
- `RestartDevice`, firmware y las operaciones `GetAllSubdevice*`.
