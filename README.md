# Banco IBIS-IP y APC_simulator

Dos aplicaciones de escritorio para Windows, en español, para probar equipos de conteo de pasajeros que hablan **IBIS-IP / VDV 301**, la norma alemana de comunicación entre equipos a bordo de autobuses y trenes.

- **Banco IBIS-IP** hace dos papeles a la vez:
  - **Cliente de pruebas:** encuentra los equipos de la red, les pide datos, se suscribe a ellos y les ordena empezar o parar de contar.
  - **Vehículo simulado:** da a los equipos lo que normalmente les daría el tren o el autobús: la **hora**, la **posición GPS** y los **datos del viaje** (vehículo, línea, paradas, puertas…).
- **APC_simulator** hace de contador de pasajeros de pruebas, para poder usar el banco sin un equipo real.

## Qué hace falta

- Un PC con Windows y Python 3.11 o superior.
- Conexión de red con el equipo que se quiere probar, en la misma red local. Puede ser un cable directo.
- Permisos de administrador, si se va a dar la hora a los equipos (ver [Hora](#hora-timeservice)).
- Opcional: los esquemas XSD de VDV 301, si se quiere comprobar que el XML que envían los equipos cumple la norma. No van incluidos. Hacen falta, en una misma carpeta:
  - `IBIS-IP_PassengerCountingService_V2.1.xsd`
  - `IBIS-IP_DoorStateService_V2.1.xsd`
  - `IBIS-IP_DeviceManagementService_V2.2.xsd`
  - y los ficheros `common` y `Enumerations` que esos esquemas incluyen.
- Opcional, solo para APC_simulator: el núcleo de conteo (el programa que lee el sensor), escuchando en `127.0.0.1:90`. Sin él, el simulador contesta con los números que se escriban en su ventana.

## Instalación y arranque

Una sola vez, desde la carpeta del proyecto:

```
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Para abrir cada aplicación:

```
.\.venv\Scripts\ibis-bench.exe
.\.venv\Scripts\APC_simulator.exe
```

Abre **un solo banco** a la vez: usa puertos que no puede compartir.

## Cómo se encuentran los equipos

Los equipos IBIS-IP se anuncian solos en la red local con **mDNS / DNS-SD**, el mismo sistema con el que se descubren impresoras o Chromecast. No hay que escribir ninguna IP: cada servicio dice su nombre, su IP, su puerto y unos datos extra (TXT), como la versión.

El banco busca estos tres tipos de anuncio:

| Tipo | Qué suele ser |
|---|---|
| `_ibisip_http._tcp` | Servicios que se usan por HTTP: conteo, gestión del equipo, puertas, información al viajero |
| `_ibisip_udp._udp` | Servicios por UDP, como la hora (TimeService) |
| `_ibisip_http._udp` | Otros servicios; solo se muestran |

Funcionamiento en la ventana:

1. Pulsa **Buscar**. El árbol del centro se va llenando con los servicios encontrados, agrupados por IP, con su puerto y sus datos TXT.
2. La lista **IP con servicios IBIS** muestra solo las tarjetas de red del PC por las que se ha visto algún equipo. **Elige ahí la IP por la que hablas con el equipo**: es la que usará el banco para recibir notificaciones, dar la hora, emitir GPS y anunciar los datos del viaje.
3. Si un equipo se apaga o se desconecta, sus servicios se marcan como **(desaparecido)** y sus botones se desactivan.

Servicios que el banco sabe manejar: `PassengerCountingService` (conteo), `DeviceManagementService` (datos del equipo) y `DoorStateService` (puertas). Si aparece otro servicio, se muestran sus datos y unos botones genéricos.

Además del anuncio inicial, el banco contesta cuando un equipo pregunta más tarde por sus servicios (hora y datos del viaje). Así, un equipo que se enciende o se reinicia con el banco ya abierto los encuentra solo. Si la conexión de red se corta y vuelve (por ejemplo, al reiniciar un equipo conectado por cable directo o al salir el PC de la suspensión), el banco lo detecta y se vuelve a anunciar; en la barra de estado aparece "mDNS reconstruido en …".

## Pedir datos a un equipo

Al seleccionar un servicio del árbol, aparecen sus botones. Cada botón abre un editor con la petición ya preparada (método, dirección y XML), que se puede revisar o cambiar antes de enviarla. El banco envía exactamente lo que se ve.

### Conteo de pasajeros (PassengerCountingService)

| Botón | Para qué sirve |
|---|---|
| GetAllData | Leer el conteo actual de todas las puertas |
| RetrieveSpecificDoorData | Leer el conteo de una puerta concreta (`DoorID`) |
| StartCounting / StopCounting | Ordenar al equipo que empiece o deje de contar en unas puertas |
| GetCountingState | Saber si el equipo está contando |
| SetCounterData | Fijar a mano los números que publica el equipo |

La página de conteo muestra, por cada puerta y cada tipo de pasajero, los datos recibidos:

- **Puerta** (`DoorID`).
- **Clase de objeto**: `Adult` (adulto), `Child` (niño), `Bike` (bicicleta), `WheelChair` (silla de ruedas), `Pram` (carrito de bebé), `Unidentified` (sin clasificar) u `Other` (otro objeto).
- **Entradas** (`In`) y **salidas** (`Out`).
- **Calidad del conteo** (`CountQuality`).
- **Estado del conteo**: si está contando o parado.
- **Estado de la puerta**: abierta o cerrada (`OpenState`) y si funciona con normalidad (`OperationState`).
- **Hora** de los datos.

Según la norma, el número de personas es **adultos + niños**. Bicicletas, sillas de ruedas y carritos cuentan solo el objeto, no a la persona que lo lleva.

### Datos del equipo (DeviceManagementService)

Muestra nombre, fabricante, número de serie, tipo de equipo, dirección web, estado, versiones de datos, mensajes de error y la lista de servicios que ofrece.

### Puertas (DoorStateService)

Muestra, por cada puerta, si está abierta o cerrada y su estado de funcionamiento.

### Suscribirse a un equipo

En vez de preguntar una y otra vez, el banco puede **suscribirse**: le dice al equipo "avísame cuando cambie algo" y el equipo le envía los datos él solo. Hay botones **Suscribir** y **Cancelar** para el conteo, el estado del conteo, los datos del equipo y las puertas.

- El banco recibe esos avisos en la IP elegida, puerto **8765** (se puede cambiar en Ajustes). Si ese puerto está ocupado, las suscripciones quedan desactivadas.
- La suscripción solo se da por hecha si el equipo la acepta.
- Al cerrar el banco, se da de baja de todo.

### Registro y comprobación del XML

El panel de registro guarda cada petición, cada respuesta y cada aviso, con la hora, la dirección, el resultado HTTP y el XML completo. En la página del CIS simulado este panel y el editor de peticiones se ocultan, porque allí no se usan; vuelven a verse al elegir un equipo en el árbol.

Si en **Ajustes** se indica la carpeta de los XSD, el banco comprueba cada XML contra la norma. Si no la cumple, avisa, pero muestra y usa los datos igualmente.

## El banco como vehículo

Un equipo de conteo instalado en un tren recibe del propio tren la hora, la posición y los datos del viaje. El banco puede darle esas tres cosas desde el panel izquierdo.

### Hora (TimeService)

**Anunciar TimeService** convierte el PC en el reloj del vehículo:

- Se anuncia en la red como `TimeService`, con la IP elegida (dato `sntp-server`) y la zona horaria `UTC+1`.
- Contesta en el puerto UDP **123** a los equipos que piden la hora (protocolo SNTP).
- Windows suele tener ocupado ese puerto con su propio servicio de hora. El banco lo para mientras da la hora y lo vuelve a arrancar al terminar. Si Windows no le deja, el banco ofrece volver a abrirse **como administrador**.
- **POLL de la hora** elige el valor del campo POLL de las respuestas, que dice cada cuánto pedir la hora. Es un exponente de 2: 6 son 64 s y 10 son 1024 s.
  - **Copiar el del equipo (norma)** devuelve el mismo valor que envió el equipo, como pide RFC 4330. Es la opción de partida.
  - Un valor de 4 (16 s) a 17 (unas 36 h) lo pone el banco por su cuenta, para probar equipos que siguen el POLL del servidor. transitIBISInterface sigue todos esos valores.
  - Se puede cambiar sin parar el servicio y se recuerda al volver a abrir el banco. El equipo no se entera hasta la siguiente vez que pide la hora; para no esperar, desmarca y vuelve a marcar **Anunciar TimeService**.
- **Solicitudes SNTP** muestra cada vez que un equipo ha pedido la hora y qué se le contestó, con el POLL de cada mensaje.

### Posición GPS (GNSS)

**Emitir GNSS** envía la posición del vehículo cada cierto tiempo, por la IP elegida, a la dirección de grupo `224.85.85.85`, puerto `6004`. Los equipos la reciben sin pedirla ni suscribirse: basta con que escuchen esa dirección.

Cada envío lleva: latitud, longitud, número de satélites, calidad de la señal, velocidad, tipo de GPS y sistema de coordenadas (WGS84).

- **Posición GNSS** permite fijar latitud y longitud, velocidad (km/h), rumbo (grados), satélites, cada cuánto se envía y la dirección y el puerto de destino. La primera vez, la posición es la estación central de Hannover (52.37670 N, 9.74100 E).
- Con una velocidad mayor que 0, la posición avanza en cada envío según el rumbo, como si el vehículo se moviera.
- **Posición GNSS** enseña siempre la última posición, no la de partida:
  - con la emisión en marcha, la actual (la misma que la barra de estado);
  - con la emisión parada, aquella en la que se quedó al parar, al cambiar de interfaz o al cerrar el banco. Se guarda entre sesiones y la siguiente emisión sigue desde ahí.
- Al pulsar **Aceptar**:
  - sin tocar nada, el vehículo sigue donde iba, sin saltos (el redondeo a 5 decimales del diálogo no le afecta);
  - si se cambia otro campo pero no la posición, la emisión se reinicia con los cambios desde la posición actual exacta;
  - si se escribe otra latitud o longitud, la emisión sigue desde la escrita.

  **Cancelar** no cambia nada. Para volver al punto de partida hay que escribir su latitud y longitud a mano.
- **Velocidad GNSS (km/h)**, en el panel izquierdo, cambia la velocidad al momento sin parar la emisión.
- La barra de estado muestra la posición actual y cuántos envíos se han hecho.

### Datos del viaje (CIS simulado)

En un vehículo real, el ordenador de a bordo ofrece el **CustomerInformationService (CIS)**: el servicio de información al viajero, que sabe qué vehículo es, qué línea hace, por qué parada va y cómo están las puertas. El botón **CIS simulado (CustomerInformationService)** abre una página en la que el banco hace ese papel. Esa página ocupa todo el espacio: el editor de peticiones y el registro de abajo, que solo sirven para hablar con un equipo, no se muestran.

**Anunciar y servir CustomerInformationService** pone el CIS en marcha: se anuncia en la red con la IP elegida, en el puerto **8090** (se puede cambiar con el servicio parado), y queda listo para que los equipos le pidan los datos o se suscriban. Este botón no suscribe a nadie: son los equipos los que, al encontrar el CIS, se suscriben o preguntan.

**Datos que ofrece el CIS**, y que se pueden cambiar en la página:

| Grupo | Datos | Ejemplo |
|---|---|---|
| Vehículo | Identificador del vehículo (`VehicleRef`) | `MN1-101` |
| Viaje | Identificador del viaje (`TripRef`), hora de salida, sentido (`RouteDirection`), idioma | `L1-0815`, 08:15 |
| Línea | Código (`LineRef`), nombre (`LineName`) y número (`LineNumber`) | `L1`, Linea 1, 1 |
| Destino | Código y nombre del destino | `L1-GAR`, Garibaldi |
| Paradas | Lista de paradas, cada una con código (`StopRef`), nombre (`StopName`) y hora prevista | `L1-PSC`, Piscinola Scampia |
| Parada actual | Número de la parada en la que está o hacia la que va (`CurrentStopIndex`) | 1 |
| Estado del vehículo | Si está en una parada o entre paradas (`LocationState`), si va por su ruta (`RouteDeviation`), estado de las puertas (`DoorState`), si se ha pedido parada (`VehicleStopRequested`), lado de salida (`ExitSide`), si avanza hacia delante (`MovingDirectionForward`) y tipo de vehículo (`VehicleMode`) | En parada, puertas abiertas, salida por la derecha, metro |

- **Parada anterior**, **Parada siguiente** y **Fijar seleccionada** mueven el vehículo por la lista; la parada actual se resalta.
- **Añadir parada** y **Quitar parada** cambian el recorrido. **Nápoles Linea 1** vuelve a los datos de partida: la Línea 1 del metro de Nápoles, 19 paradas de Piscinola Scampia a Garibaldi.
- Al abrir alguna puerta, el estado pasa a "en parada"; con todas cerradas, a "entre paradas".
- Cualquier cambio se aplica al momento, sin reiniciar el servicio.

**Campos opcionales estándar.** Además de lo anterior, el CIS envía los campos opcionales de la norma VDV 301-2-3 (tabla 3 de AllData) y de las estructuras comunes de IBIS-IP V2.2. No envía ningún campo que no esté en la norma. Se controlan en el grupo **Campos opcionales (VDV 301-2-3)** y en las columnas nuevas de la tabla de paradas:

| Dónde | Campos | Ejemplo |
|---|---|---|
| Estado del vehículo | Estado del viaje (`TripState`), pánico (`InPanic`), megafonía activa (`SpeakerActive`), información al viajero activa (`StopInformationActive`), modo del vehículo según NeTEx (`MyOwnVehicleMode`: modo y submodo) | En viaje, metro / metro |
| Viaje | Retraso en segundos (`TimetableDelay`, negativo = adelanto), texto adicional (`AdditionalTextMessage`, `AdditionalAnnouncement` cada 5 minutos) | 0 s, "Benvenuti a bordo" |
| Viaje siguiente | Un segundo `TripInformation` con la vuelta: mismo recorrido al revés, viaje `TripRef-R`, sentido `Backward`, sale 5 minutos después de llegar al final | `L1-0815-R` |
| Contenido global | `GlobalDisplayContent`, con la línea y el texto como destino | "Fuori servizio" |
| Rótulo de cada parada | `DisplayContentRef`, nombre corto de línea y de destino, `LineCode`, las 2 paradas siguientes como `ViaPoint`, el texto adicional como `AdditionalInformation` | |
| Paradas (columnas) | Nombre alternativo (`StopAlternativeName`), andén (`Platform`), zona (`FareZone`), distancia a la siguiente en metros (`DistanceToNextStop`), transbordo | Museo: "Museo Nazionale", andén 1, zona NA1 |
| Paradas (automático) | Anuncio de la parada (`StopAnnouncement`), hora real de llegada a las paradas ya pasadas (`RecordedArrivalTime`, hora prevista + retraso) | |
| Transbordo | Se escribe como "línea destino", por ejemplo `L2 Pozzuoli`, y se envía como `Connection`: transbordo con la línea y destino, estado OK, modo y salida prevista 3 minutos después de la llegada | Museo y Garibaldi: L2 Pozzuoli; Municipio: L6 Mergellina |

- Una celda vacía o a 0 en la tabla de paradas no se envía. Lo mismo el texto adicional y el contenido global vacíos.
- **Enviar campos opcionales estándar** viene marcada. Desmarcada, el CIS envía solo los campos de la tabla anterior, como antes.
- Lo que lee hoy transitIBISInterface (vehículo, viaje, parada, línea, destino y estado) no cambia con los campos opcionales; las pruebas lo comprueban.

**Dos maneras de que un equipo reciba estos datos:**

1. **Suscripción (recomendada).** El equipo se suscribe una vez y, a partir de ahí, el banco le envía los datos:
   - justo después de suscribirse;
   - cada vez que cambia algo (parada, puertas, línea, viaje…);
   - cuando se pulsa **Enviar ahora**.

   El equipo repite la suscripción de vez en cuando para confirmar que sigue activa; cada vez que lo hace, recibe también los datos actuales. Si un equipo no contesta a 3 envíos seguidos, el banco lo quita de la lista.
2. **Petición.** El equipo pregunta cuando quiere (`GetAllData`) y el banco le contesta con los datos actuales. No hace falta suscribirse.

**Tablas de la página:**

- **Suscriptores activos**: qué equipos están suscritos (IP, puerto, desde cuándo, último envío, resultado y fallos).
  - **Quitar suscriptor** da de baja a un equipo desde el banco, para simular que el CIS lo pierde.
  - **Enviar ahora** reenvía los datos al equipo seleccionado, o a todos si no hay ninguno seleccionado.
- **Aceptar suscripciones** viene marcada. Si se desmarca, el banco rechaza las suscripciones nuevas y los equipos tienen que pedir los datos. Sirve para comprobar que un equipo sabe funcionar en los dos modos.
- **Peticiones recibidas y notificaciones enviadas**: cada petición, suscripción y envío, con la hora, el equipo, el resultado y un detalle (por ejemplo, "suscriptor nuevo", "ya suscrito, renovado" o el error de un envío fallido). **Vaciar** limpia la tabla.

Las suscripciones se pierden al parar el CIS, cambiar de IP o cerrar el banco. Los equipos deben volver a suscribirse solos.

Para ver a mano lo que entrega el CIS, sin suscribirse (cambia la IP por la del PC del banco):

```
# Desde PowerShell
(Invoke-WebRequest -UseBasicParsing http://192.168.4.10:8090/CustomerInformationService/GetAllData).Content

# Desde bash, por ejemplo en el equipo por SSH
curl -s http://192.168.4.10:8090/CustomerInformationService/GetAllData
```

## Uso con transitIBISInterface

transitIBISInterface es el programa de los equipos de conteo de VisualCounter. Con el banco abierto, el equipo usa sus servicios sin configurar nada:

| Del banco | Qué hace el equipo |
|---|---|
| Hora | Encuentra el TimeService, pone en hora su reloj y el del núcleo de conteo, y lo repite cada unos 17 minutos |
| GPS | Escucha la posición en `224.85.85.85:6004` y anota en su log cada cambio |
| Datos del viaje | Se suscribe al CIS y recibe cada cambio. Si el CIS no acepta la suscripción, pregunta cada 5 segundos y sigue intentando suscribirse. Si el CIS desaparece, borra los datos del viaje |
| Conteo | Contesta a las peticiones y suscripciones del banco con las clases `Adult`, `Child`, `Bike`, `WheelChair` y `Pram` |

Cuando cambian los datos del viaje, el equipo escribe en su log una línea por grupo, solo con lo que ha cambiado y su valor actual:

```
CisConsumerTask --> Stop (notification): CurrentStopIndex=2, StopRef=L1-CHI, StopName=Chiaiano
CisConsumerTask --> Vehicle state (notification): LocationState=AtStop, DoorState=DoorsOpen
CisConsumerTask --> Vehicle (notification): VehicleRef=MN1-101
CisConsumerTask --> Trip (notification): TripRef=L1-0815, RouteDirection=Forward
CisConsumerTask --> Line (notification): LineRef=L1, LineName=Linea 1, LineNumber=1
```

Entre paréntesis indica cómo le llegaron los datos: `notification` (por suscripción) o `GetAllData` (por petición). El equipo incluye el vehículo, el viaje y la parada en el informe de conteo que entrega (`VehicleID`, `ServiceJourneyID`, `StopRef`).

No importa qué arranque antes, el banco o el equipo: en los dos casos el equipo encuentra los servicios del banco solo.

## APC_simulator

Hace de contador de pasajeros de pruebas.

- **Publicar PassengerCountingService** lo anuncia en la red, en el puerto **8080**, con el nombre `APC-1.local.` (se puede cambiar). El banco lo encontrará como cualquier equipo real.
- **Buscar TimeService y sincronizar** busca la hora en la red (por ejemplo, la del banco) y muestra la hora recibida. No cambia el reloj de Windows.
- El grupo **Respuesta del puerto 8080** fija lo que contestará: puerta, clase, entradas, salidas, calidad, estado de la puerta y si acepta o rechaza los datos. Si **Aceptar datos** está desmarcado, el texto de al lado se envía como motivo del rechazo.
- **Leer conteo del núcleo al pedir una puerta** hace que, al pedirle una puerta concreta, tome las entradas y salidas del sensor real en vez de las de la ventana.

Qué contesta a cada petición:

| Petición | Respuesta |
|---|---|
| GetAllData | El conteo escrito en la ventana |
| RetrieveSpecificDoorData | La puerta pedida, con el conteo de la ventana o del núcleo. Cada respuesta se guarda en un fichero `PassengerCountingService_AAAA-MM-DD_HH-MM-SS.txt` |
| StartCounting | Acepta y ordena al núcleo empezar a contar y poner los contadores a cero |
| StopCounting | Acepta y ordena al núcleo parar |
| SetCounterData | Acepta y copia los números recibidos en la ventana |
| Cualquier otra | Error 404 |

Al arrancar, si hay núcleo, el simulador lo pone en modo de puerta manual. Si no hay núcleo, lo avisa una vez y sigue contestando con los datos de la ventana.

## Ciclo típico de una parada

1. El cliente ordena **StartCounting** al llegar a la parada. El contador acepta, pone los contadores a cero y empieza a contar.
2. Con las puertas abiertas, el contador va sumando entradas y salidas.
3. El cliente ordena **StopCounting** al cerrar puertas. El contador deja de contar.
4. El cliente pide **RetrieveSpecificDoorData** de cada puerta y recibe el total de la parada.

**GetAllData** solo lee el estado: no arranca ni para el conteo.

## Ajustes

El banco recuerda entre sesiones: la última IP elegida, la carpeta de los XSD y si se comprueban, el puerto de suscripciones, el tiempo de espera de las peticiones (5 segundos de partida), la configuración del GPS y los datos y el puerto del CIS.

La barra de estado de abajo resume en todo momento: suscripciones, hora, GPS, CIS (con su número de suscriptores) y el último error.

## Qué no hace

- No sustituye al núcleo de conteo ni al sensor.
- No sube informes por SFTP.
- No incluye los documentos ni los esquemas de la norma VDV 301.
- No permite reiniciar el equipo, actualizar firmware ni gestionar subequipos.
