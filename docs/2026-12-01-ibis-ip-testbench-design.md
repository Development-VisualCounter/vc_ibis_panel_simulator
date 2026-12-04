# Banco de pruebas IBIS-IP

Fecha: 2026-12-01

Aplicación de escritorio para descubrir un dispositivo IBIS-IP en la red local y depurarlo. La primera versión habla con hardware real. Hay dos pares de referencia. El sensor iris IRMA anuncia `DeviceManagementService`, `PassengerCountingService` y `DoorStateService`. El servidor de pruebas `C:\Users\David\Documents\ibis_ip\ibis_apc_server_v3.8.py`, con el anuncio mDNS de `ibis_apc_publish.py`, ya responde a `PassengerCountingService` en el puerto 8080.

## Alcance

La aplicación hace cuatro cosas.

1. Descubre servicios DNS-SD de los tipos `_ibisip_http._tcp.local.`, `_ibisip_http._udp.local.` y `_ibisip_udp._udp.local.`.
2. Llama por HTTP a las operaciones de lectura de DeviceManagement, PassengerCounting y DoorState, y muestra el XML de ida y vuelta.
3. Se suscribe a esas operaciones. Un servidor HTTP local recibe los POST del dispositivo.
4. Puede cambiar el conteo con `StartCounting`, `StopCounting` y `SetCounterData`.

La interfaz está en español. El stack es Python 3.11 o superior y PySide6. El sistema de desarrollo es Windows.

## Fuera de esta versión

- Anunciarse como dispositivo IBIS-IP.
- ITxPT.
- `RestartDevice` y las operaciones de actualización de DeviceManagement.
- Operaciones de subdispositivos (`GetAllSubdevice*`).
- Decodificar el contenido UDP. Esos servicios solo se listan.
- Pruebas automáticas de la ventana Qt.
- Copiar los XSD al repositorio.
- Reescribir el servidor de `C:\Users\David\Documents\ibis_ip` ni el enlace TCP con el núcleo de conteo. Ese proceso sigue siendo el dispositivo de pruebas. El banco es el cliente.
- El cliente GET de `SystemManagementService` y la copia de ficheros que hay en esa misma carpeta.

## Arquitectura

El paquete `ibis_bench` no importa Qt. `ibis_bench.ui` es la ventana.

```
src/ibis_bench/
  discovery.py    navegador zeroconf
  xmlops.py       construcción del XML de petición
  client.py       HTTP GET y POST
  subscribe.py    servidor que recibe los callbacks
  parse.py        campos para las fichas
  xsdcheck.py     validación opcional
  model.py        registros compartidos
  ui/
    main_window.py
    discovery_page.py
    device_page.py
    apc_page.py
    door_page.py
    transcript.py
tests/
pyproject.toml
```

Dependencias: PySide6, zeroconf, httpx, lxml.

Zeroconf y el servidor de suscripción no tocan widgets. Dejan eventos en una `queue.Queue`. Un `QTimer` de 200 ms los pasa a la interfaz. Las peticiones HTTP salen de un solo hilo de trabajo, en el orden en que se pulsan.

Los XSD se leen de una carpeta configurable. El valor inicial es `C:\Users\David\Documents\itxpt-vdv\VDV301-VDV-301-2.3`. Esa carpeta ya contiene `IBIS-IP_PassengerCountingService_V2.1.xsd`, `IBIS-IP_DoorStateService_V2.1.xsd` y `IBIS-IP_DeviceManagementService_V2.2.xsd`, con los `include` de `common` y `Enumerations` al lado. No hay un XSD de DeviceManagement 2.1 en esa carpeta. Las peticiones de DeviceManagement usan los nombres de operación que existen en el XSD 2.2. El dispositivo de referencia anuncia la versión 2.1.1.

## Descubrimiento

El usuario elige un interfaz de red IPv4 que esté levantado y que no sea loopback. La búsqueda usa ese interfaz.

Cada alta trae nombre de instancia, tipo, direcciones, puerto y todas las claves TXT. La baja quita el servicio del árbol. Si el servicio seleccionado desaparece, la ficha se queda en lo último recibido y el envío se desactiva.

Se agrupa por una dirección IPv4. Si hay varias, se prefiere la que no sea link-local (fuera de 169.254.0.0/16). Una IP es un dispositivo. Bajo ella cuelgan sus servicios. Un servicio sin IPv4 se muestra y no admite envíos HTTP.

Solo `_ibisip_http._tcp` tiene acciones HTTP. `_ibisip_http._udp` y `_ibisip_udp._udp` muestran el TXT y nada más.

El nombre de servicio se reconoce por prefijo conocido: `DeviceManagementService`, `PassengerCountingService`, `DoorStateService`. El resto del nombre de instancia es el nombre de dispositivo, que puede llevar guiones bajos (`i6_0600006653`).

Claves TXT que la llamada usa: `path` y `operations`. `operations` se parte por `;`. El resto de claves se muestran tal cual.

## HTTP y XML

El método, la URL y el cuerpo se ven en el editor antes de enviar. Se envía lo que hay escrito ahí.

La ruta por defecto depende del TXT.

- Si `path` viene en el TXT, la URL es `http://{ipv4}:{puerto}/{path}/{operación}`. `path` va sin barras en los extremos. Así encaja el IRMA, que anuncia `path=apc`.
- Si `path` no viene, y el servicio es conocido, la URL es `http://{ipv4}:{puerto}/{NombreDeServicio}/{operación}`. El publicador de pruebas solo anuncia `version=2.1`, y el servidor escucha en `/PassengerCountingService/GetAllData` y en las rutas hermanas. El nombre de instancia `PassengerCountingService._ibisip_http._tcp.local.` no lleva sufijo de dispositivo.

La operación de la URL es el nombre corto (`GetAllData`, `StartCounting`), no el nombre del elemento XML.

El método por defecto en `PassengerCountingService`, copiado de `ibis_apc_server_v3.8.py`:

| Operación | Método |
| --- | --- |
| GetAllData | GET, sin cuerpo |
| RetrieveSpecificDoorData | POST |
| StartCounting | POST |
| StopCounting | POST |
| SetCounterData | POST |

El resto de operaciones, incluidas las de DeviceManagement, DoorState y las suscripciones, salen como POST. El editor permite cambiar el método de cualquiera antes de enviarla. Un GET no lleva cuerpo.

En un POST la cabecera es `Content-Type: application/xml; charset=utf-8`. Timeout por defecto 5 s, configurable. No se siguen redirecciones. El código y el cuerpo entran en la transcripción. Una respuesta `text/xml` se trata como XML, igual que `application/xml`. El servidor de pruebas contesta `text/xml`.

Las peticiones que genera el banco no llevan espacio de nombres. Los XSD de esa carpeta no declaran `targetNamespace`. Las respuestas del servidor de pruebas declaran `xmlns="http://www.w3.org/2001/XMLSchema"`. El parser compara el nombre local del elemento y deja de lado el espacio de nombres.

Un tipo `IBIS-IP.*` (`string`, `int`, `boolean`, `dateTime`, `NMTOKEN`, `anyURI`) se escribe así:

```xml
<SerialNumber>
  <Value>0600006653</Value>
</SerialNumber>
```

`ErrorCode` solo aparece en respuestas. Una enumeración usada como tipo del elemento va en texto directo. `ObjectClass` es un caso: `<ObjectClass>Adult</ObjectClass>`. `DeviceClass` igual.

Petición vacía:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<DeviceManagementService.GetDeviceInformationRequest/>
```

Suscripción:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<PassengerCountingService.SubscribeAllDataRequest>
  <Client-IP-Address><Value>192.168.0.20</Value></Client-IP-Address>
  <ReplyPort><Value>8765</Value></ReplyPort>
  <ReplyPath><Value>/PassengerCountingService/AllData</Value></ReplyPath>
</PassengerCountingService.SubscribeAllDataRequest>
```

`StartCounting` y `StopCounting` llevan `DoorIdList` con uno o más `DoorID`. Cada `DoorID` es `IBIS-IP.NMTOKEN`, así que lleva `Value`.

`SetCounterData` lleva un `DoorSetList` por puerta. Dentro van `DoorID` y uno o más `CountSet`. Cada `CountSet` tiene `ObjectClass`, `In`, `Out` y, si el usuario lo rellena, `CountQuality`. `In` y `Out` son `IBIS-IP.int`.

Antes de enviar, la ventana muestra método, URL y cuerpo. Lo que se envía es lo que hay en el editor en ese momento.

Si el TXT anuncia una operación que no está en la lista fija, por ejemplo `passengerdoorcount`, aparece un botón extra. El cuerpo inicial es un elemento vacío `{Servicio}.{token}Request`, con el token tal como viene en el TXT. El usuario puede reescribir URL y cuerpo antes de enviarlo.

## Operaciones

DeviceManagement. Lectura y suscripción. Sin reinicio y sin actualización.

| Operación | Suscripción |
| --- | --- |
| GetDeviceInformation | Subscribe / Unsubscribe DeviceInformation |
| GetDeviceConfiguration | no |
| GetDeviceStatus | Subscribe / Unsubscribe DeviceStatus |
| GetDeviceErrorMessages | Subscribe / Unsubscribe DeviceErrorMessages |
| GetServiceInformation | Subscribe / Unsubscribe ServiceInformation |
| GetServiceStatus | Subscribe / Unsubscribe ServiceStatus |

PassengerCountingService 2.1.

- GetAllData, SubscribeAllData, UnsubscribeAllData
- RetrieveSpecificDoorData, con un `DoorID`
- GetCountingState, SubscribeCountingState, UnsubscribeCountingState
- StartCounting, StopCounting, SetCounterData

DoorStateService 2.1.

- GetDoorOpenStates, SubscribeDoorOpenStates, UnsubscribeDoorOpenStates
- GetDoorOperationStates, SubscribeDoorOperationStates, UnsubscribeDoorOperationStates
- RetrieveSpecificDoorOpenState, RetrieveSpecificDoorOperationState, cada una con un `DoorID`

## Suscripciones

El listener escucha en la IPv4 del interfaz elegido. Puerto inicial 8765, configurable. Si el puerto está ocupado, la barra de estado lo dice y los botones de suscripción se quedan desactivados hasta que el listener arranca.

`Client-IP-Address` es esa misma IPv4. `ReplyPort` es el puerto del listener. `ReplyPath` por defecto:

| Operación | ReplyPath |
| --- | --- |
| DeviceInformation | /DeviceManagementService/DeviceInformation |
| DeviceStatus | /DeviceManagementService/DeviceStatus |
| DeviceErrorMessages | /DeviceManagementService/DeviceErrorMessages |
| ServiceInformation | /DeviceManagementService/ServiceInformation |
| ServiceStatus | /DeviceManagementService/ServiceStatus |
| AllData | /PassengerCountingService/AllData |
| CountingState | /PassengerCountingService/CountingState |
| DoorOpenStates | /DoorStateService/DoorOpenStates |
| DoorOperationStates | /DoorStateService/DoorOperationStates |

El listener acepta un POST en cualquier ruta. Guarda la ruta, las cabeceras y el cuerpo. El parseo mira el elemento raíz, no la ruta.

Una suscripción queda activa cuando la respuesta trae `Active` con valor verdadero. `OperationErrorMessage`, o `Active` falso, no la dan de alta. La identidad para cancelar es la tripleta `Client-IP-Address`, `ReplyPort`, `ReplyPath` enviada en el subscribe, repetida en el unsubscribe del mismo servicio.

Al cerrar la ventana se envía unsubscribe de cada suscripción activa, con el timeout HTTP, y después se cierran el listener y zeroconf aunque el dispositivo no conteste.

No hay alarma por ausencia de callbacks. Hay dispositivos que solo envían cuando el dato cambia. La barra de estado muestra la dirección del listener para poder comprobar la red a mano.

## Qué enseña cada ficha

El parseo lee `Value` si ese hijo existe. Si no existe, lee el texto del elemento. Así entra tanto el XML del esquema como un dispositivo que aplana el envoltorio. Si junto a `Value` viene `ErrorCode`, la ficha lo muestra al lado del dato.

El parser busca esos elementos bajo la raíz que llegue, por nombre local. Vale tanto `PassengerCountingService.GetAllDataResponse` como un `AllData` suelto, con o sin `xmlns`, y lo mismo para el resto de respuestas y callbacks. Si faltan los campos esperados, la ficha dice que no hay datos interpretados. El XML de la transcripción sigue visible.

`GetAllData` y `RetrieveSpecificDoorData` del servidor de pruebas traen el estado de la puerta dentro de `CountingData/State` (`OpenState` y `OperationState`). Esa fila de conteo muestra también esos dos valores. La ficha de DoorState sigue leyendo un `DoorStateService` cuando el dispositivo lo anuncia.

DeviceManagement.

- Información: `DeviceName`, `Manufacturer`, `SerialNumber`, `DeviceClass`, `WebInterfaceAddress`. Cada `DataVersion` se lista como `DataType` y `VersionRef`.
- Estado: `DeviceState`. Valores previstos: `running`, `defective`, `notavailable`, `readyForShutdown`.
- Errores: por cada `ErrorMessage`, `Message-ID`, `TimeStamp`, `MessageType`, `MessageText`.
- Servicios: `ServiceName`, `IBIS-IP-Version`, `Autostart` en la información, y `ServiceState` en el estado. Valores previstos de estado: `running`, `notrunning`, `defective`, `standby`, `starting`.

PassengerCounting. Una fila por `DoorID` y `ObjectClass`.

- Clases: `Adult`, `Child`, `Bike`, `WheelChair`, `Pram`, `Unidentified`, `Other`.
- Columnas: entradas (`In`), salidas (`Out`), `CountQuality` (`Regular`, `Defect`, `Sabotage`, `Other`).
- Estado de conteo de esa puerta: `StartRequested`, `Started`, `StopRequested`, `Stopped`.
- `TimeStamp` de la estructura.

DoorState. Una fila por `DoorID`.

- Apertura: `DoorsOpen`, `AllDoorsClosed`, `SingleDoorOpen`, `SingleDoorClosed`.
- Operación: `Locked`, `Normal`, `EmergencyRelease`.
- `TimeStamp`.

`OperationErrorMessage` en una respuesta, o `ErrorMessage` cuando el esquema lo usa como alternativa a los datos, se muestra en la ficha como error de la operación. `DataAccepted` falso en `StartCounting`, `StopCounting` o `SetCounterData` se muestra junto con `ErrorInformation`.

## Ventana

Tres zonas.

Izquierda. Selector de interfaz, botones de buscar y parar, árbol de dispositivos por IP y servicios debajo. Al elegir un dispositivo se ve el resumen de servicios presentes. Al elegir un servicio se abre su ficha.

Centro. La ficha del servicio, con los botones de la sección de operaciones y los botones extra del TXT. Un servicio que no es uno de los tres conocidos solo tiene el TXT y esos botones extra.

Abajo, siempre visible. Transcripción. Cada fila tiene hora, dirección, URL y código HTTP. La dirección es envío, respuesta o callback. Al elegir una fila se ve el XML con sangría. Se guardan como mucho 2000 filas. Al pasar de ahí se tira la más antigua.

El editor de la petición vive encima de la transcripción: método, URL y cuerpo, y el botón de enviar. Una casilla activa la validación XSD de la respuesta. Si no valida, la fila lleva un aviso. La respuesta se muestra igual. El `xmlns` que pone el servidor de pruebas puede hacer fallar esa validación. Sigue siendo un aviso.

Barra de estado: `ip:puerto` del listener, número de suscripciones activas, último error.

Ajustes, guardados con `QSettings` de la organización `ibis-bench`: último interfaz, carpeta de XSD, puerto del listener, timeout HTTP, casilla de validar.

## Errores

Un fallo no cierra la aplicación. Queda en la transcripción y en la barra de estado.

- El interfaz no admite el socket de mDNS. La tabla se queda vacía y el mensaje dice la causa.
- Conexión rechazada, timeout o cuerpo que no es XML. La fila guarda el código HTTP, si lo hubo, y el cuerpo como texto.
- La carpeta de XSD no está, o un esquema no carga. La casilla de validar informa de la ruta. Las peticiones se siguen enviando.
- El XSD 2.2 de DeviceManagement pide al menos diez `ErrorMessage`. Un dispositivo real puede enviar menos. Eso es un aviso de validación, no un fallo de la operación.
- El hilo de trabajo convierte una excepción en una fila de transcripción.

La respuesta se decodifica con el charset de `Content-Type`. Si no viene, se usa UTF-8 con reemplazo de bytes inválidos.

## Pruebas

`pytest` cubre el núcleo. No abre ventana y no necesita el IRMA.

- `xmlops` genera el XML de una petición vacía, de una suscripción con los tres campos dentro de `Value`, de `StartCounting` y `StopCounting` con lista de `DoorID`, y de `SetCounterData` con puerta, clase, entradas y salidas.
- `parse` usa XML escrito en el propio test. Cubre el hijo `Value`, el texto directo, `OperationErrorMessage`, `ErrorCode`, la ausencia de campos, y una respuesta con la forma de `RetrieveSpecificDoorData` del servidor v3.8, incluido `xmlns="http://www.w3.org/2001/XMLSchema"` y `CountingData/State`.
- `client` habla con un servidor HTTP del test. Comprueba un GET a `/PassengerCountingService/GetAllData` sin cuerpo, un POST a `/PassengerCountingService/StartCounting`, el `Content-Type` del POST, el cuerpo y el timeout. Una respuesta `text/xml` se parsea.
- El listener arranca en `127.0.0.1`. Un POST de conteo aparece en la cola.
- El descubrimiento se prueba con un `ServiceInfo` falso: IPv4, puerto y TXT. Sin multicast.
- `xsdcheck` valida un documento que encaja y otro que no, si la carpeta de esquemas existe. Si no existe, ese test se omite.

Contra el servidor v3.8, a mano: el servicio sale en el árbol por mDNS, `GetAllData` llega por GET, y `RetrieveSpecificDoorData`, `StartCounting`, `StopCounting` y `SetCounterData` llegan por POST. Ese servidor no tiene suscripciones. El estado de puerta de esa respuesta se ve en la fila de conteo.

Contra el IRMA, a mano: el dispositivo sale en el árbol, `GetDeviceInformation` rellena la ficha, `GetAllData` rellena la tabla de puertas, una suscripción recibe al menos un callback, y `StartCounting` seguido de `StopCounting` en una puerta devuelve `DataAccepted`. Si `GetAllData` por GET no es el método que acepta el IRMA, se repite en POST desde el editor.
