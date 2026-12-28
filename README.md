# Sistema de identificación y recuperación de mascotas mediante códigos QR

Sistema web desarrollado con Django para la gestión de mascotas, propietarios, placas QR y reportes de mascotas encontradas.  
El objetivo principal es facilitar la identificación de una mascota mediante un código QR físico y permitir que una persona que la encuentre pueda consultar su perfil, reportar el hallazgo y compartir una ubicación aproximada bajo consentimiento.

## Descripción general

Este proyecto implementa una solución web para asociar placas QR únicas a mascotas registradas.  
Cada placa QR apunta a una URL dinámica del sistema. Cuando una persona escanea el código, puede visualizar información básica de la mascota, consultar los medios de contacto autorizados y enviar un reporte de hallazgo.

El sistema incorpora opciones de privacidad para que el propietario decida si desea mostrar públicamente sus datos de contacto o si prefiere que se muestre información de una asociación civil intermediaria.

## Funcionalidades principales

- Registro y gestión de propietarios.
- Registro y edición de mascotas.
- Generación de placas QR por tipo de mascota.
- Clasificación de placas para perro, gato u otro tipo de mascota.
- Descarga de códigos QR en formato PNG.
- Vista de impresión para placas QR.
- Asignación de placas QR disponibles a mascotas registradas.
- Liberación automática de placas QR al eliminar una mascota.
- Perfil público de mascota accesible mediante QR.
- Control de privacidad de datos del propietario.
- Contacto alternativo por WhatsApp del equipo cuando el dueño oculta sus datos.
- Botón de WhatsApp en el perfil público con el mensaje y la ubicación ya escritos.
- Avisos por correo y Telegram cuando escanean la placa o reportan a la mascota, con reintentos si falla el proveedor.
- Modo extraviada: aviso en rojo en el perfil y avisos urgentes.
- Ficha médica con alergias, medicamentos, vacunas y veterinario.
- Tienda con carrito que arma el pedido por WhatsApp (productos editables en el admin de Django).
- Páginas públicas de consejos de cuidado, manual de usuario y contacto.
- Validación de formularios en el servidor y en el navegador, con mensajes en español.
- Reutilización de propietarios existentes para evitar duplicados.
- Reporte público de mascota encontrada.
- Registro de ubicación aproximada bajo consentimiento del usuario.
- Consulta de ubicación mediante Google Maps.
- Panel de seguimiento de reportes.
- Cierre de reportes con resultado final: mascota encontrada, falsa alarma, duplicado, no localizada u otro.

## Tecnologías utilizadas

- Python
- Django
- PostgreSQL
- HTML
- CSS
- Bootstrap
- JavaScript
- QRCode
- Geolocation API del navegador
- Google Maps mediante enlaces de coordenadas

## Flujo general del sistema

1. El administrador genera placas QR desde el sistema.
2. Las placas quedan registradas como disponibles.
3. Las placas pueden descargarse en PNG o imprimirse.
4. Al registrar una mascota, se selecciona una placa disponible.
5. La placa queda asociada a la mascota.
6. Al escanear el QR, se abre el perfil público de la mascota.
7. El sistema muestra datos de contacto según la configuración de privacidad.
8. La persona que encuentra la mascota puede enviar un reporte.
9. Si acepta compartir ubicación, se registran latitud y longitud aproximadas.
10. El administrador revisa el reporte y lo marca como pendiente, en seguimiento o resuelto.

## Privacidad

El sistema permite configurar si los datos del propietario serán visibles en el perfil público de la mascota.

Si el propietario acepta mostrar sus datos, el perfil puede mostrar nombre, teléfono y correo.  
Si no acepta, el sistema muestra datos de una asociación civil intermediaria para apoyar en el proceso de recuperación.

La ubicación solo se solicita mediante permiso explícito del navegador. Si el usuario no acepta compartirla, puede enviar una referencia manual del lugar donde encontró a la mascota.

## Estado del proyecto

La versión beta funcional que se describe en el artículo está etiquetada como `v0.1-beta`.

La rama principal se está preparando para producción: la configuración se lee de variables de entorno, las vistas de gestión piden inicio de sesión y el repositorio incluye lo necesario para desplegar en Heroku.

## Limitaciones actuales

- La geolocalización es aproximada y depende del navegador, dispositivo, señal GPS, red WiFi o datos móviles.
- Para pruebas remotas se recomienda utilizar un túnel HTTPS temporal como ngrok.
- La autenticación está orientada al panel administrativo y gestión interna.
- Los avisos automáticos llegan por correo y Telegram; por WhatsApp solo se abren mensajes que envía la persona (no hay API de WhatsApp Business).
- La tienda no cobra en línea: el pedido se confirma y se paga por WhatsApp.
- Los dueños no tienen cuenta: el modo extraviada y la ficha médica los captura el equipo.
- No incluye aplicación móvil nativa.
- No incluye reconocimiento visual de mascotas mediante inteligencia artificial.

## Requisitos

- Python 3.12 (ver `.python-version`)
- PostgreSQL
- pip
- virtualenv o entorno virtual equivalente

## Instalación local

Clonar el repositorio:

```bash
git clone https://github.com/luisleonanaya/sistema-codigo-mascotas-qr.git
cd sistema-codigo-mascotas-qr
```

Crear el entorno e instalar dependencias:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements-dev.txt
```

Crear la base de datos y el archivo de configuración local:

```bash
createdb mascotas_db
cp .env.example .env   # y edita los valores
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Para probar desde un teléfono con ngrok, pon la URL `https://` del túnel en `SITE_URL`, `DJANGO_ALLOWED_HOSTS` y `DJANGO_CSRF_TRUSTED_ORIGINS`.

## Pruebas

```bash
coverage run -m pytest
coverage report
```

GitHub Actions corre las mismas pruebas contra PostgreSQL 16 en cada *pull request*, junto con `manage.py check --deploy`.

## Variables de entorno

| Variable | Uso |
| --- | --- |
| `DJANGO_SECRET_KEY` | Clave secreta. Obligatoria cuando `DJANGO_DEBUG` es falso. |
| `DJANGO_DEBUG` | `True` solo en desarrollo. Por omisión es falso. |
| `DJANGO_ALLOWED_HOSTS` | Dominios permitidos, separados por comas. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Orígenes con `https://`, separados por comas. |
| `DATABASE_URL` | Conexión a PostgreSQL (Heroku la define sola). |
| `SITE_URL` | Dominio con el que se generan los QR, p. ej. `https://codigomascotasqr.me`. |
| `R2_BUCKET` | Nombre del bucket de Cloudflare R2 para las fotos. Si se define, las fotos van a R2. |
| `R2_ACCOUNT_ID` | ID de la cuenta de Cloudflare (forma el endpoint de R2). |
| `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` | Token de API de R2 con permiso de lectura y escritura sobre ese bucket. |
| `DJANGO_SERVE_MEDIA` | Sirve `/media/` desde Django cuando las fotos están en disco local (desarrollo). |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | Cuenta que manda los avisos por correo. Si faltan, los avisos esperan hasta 48 horas en la cola y el panel lo dice; en desarrollo salen por consola. |
| `WHATSAPP_EQUIPO` | WhatsApp del equipo con lada de país (ej. `5215512345678` o `525512345678`). Lo usan los botones de "Pide tu placa" y los mensajes cuando el dueño oculta su número. |
| `PRECIO_PLACA` | Precio que muestra la página de inicio (ej. `$150 MXN`). |
| `ALERTAS_EMAIL` | Correos del equipo que reciben cada aviso, separados por comas. |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Bot de Telegram que avisa al grupo del equipo (opcional). |
| `TELEGRAM_CHAT_DIFUSION` | Grupo o canal de la comunidad: recibe solo avisos de extraviadas y recuperadas, sin datos del dueño (opcional). |
| `AVISOS_MINUTOS_ENTRE_ESCANEOS` | Minutos mínimos entre dos avisos iguales de la misma mascota (30 por defecto). |

Las claves nunca se guardan en el repositorio.

## Despliegue en Heroku

```bash
heroku create nombre-de-la-app
heroku addons:create heroku-postgresql:essential-0
heroku config:set DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(50))')"
heroku config:set DJANGO_ALLOWED_HOSTS=nombre-de-la-app.herokuapp.com
heroku config:set DJANGO_CSRF_TRUSTED_ORIGINS=https://nombre-de-la-app.herokuapp.com
heroku config:set SITE_URL=https://nombre-de-la-app.herokuapp.com
git push heroku master
heroku run python manage.py createsuperuser
```

Las fotos no pueden quedarse en el disco de Heroku, que se borra en cada reinicio. Se guardan en Cloudflare R2:

1. En Cloudflare → R2, crear un bucket privado (por ejemplo `mascotacontigo-fotos`).
2. En *Manage R2 API Tokens*, crear un token con permiso *Object Read & Write* limitado a ese bucket.
3. Definir en Heroku `R2_BUCKET`, `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID` y `R2_SECRET_ACCESS_KEY`.

El bucket sigue privado: cada foto se muestra con un enlace firmado que caduca en una hora. Antes de guardarla, el sistema reorienta la foto, la reduce a 1600 px de lado, la convierte a JPEG, le quita los metadatos (incluida la ubicación GPS que guardan muchos celulares) y le asigna un nombre aleatorio.

### Avisos

Cuando alguien abre el perfil de una mascota desde su placa, comparte su ubicación o envía un reporte de "Encontré esta mascota":

- el dueño recibe un correo, si aceptó recibir avisos al registrarse;
- los correos de `ALERTAS_EMAIL` reciben el mismo aviso, con el enlace al reporte en el sistema;
- si hay bot de Telegram configurado, el grupo del equipo recibe el aviso al momento.

Cada aviso se guarda en la base en la misma transacción que el reporte o el escaneo (tabla `Aviso`) y lo envía `empresa/cola.py`:

- si el correo o Telegram no responden, ese canal descansa de 5 segundos a 5 minutos y se vuelve a intentar, durante 48 horas;
- si el servidor se reinicia, los pendientes salen al volver a arrancar;
- el límite de avisos por mascota se cuenta en la base, así que es el mismo aunque haya varios procesos;
- el panel administrativo dice si hay avisos sin entregar y por qué, y el detalle de cada reporte muestra los suyos.

No hace falta un proceso aparte ni cambiar el `Procfile`: Gunicorn lee `gunicorn.conf.py` y cada proceso web atiende la cola en segundo plano.

Los avisos no se mandan por visitas de administradores con sesión iniciada, ni por las vistas previas de enlaces (WhatsApp, Facebook, buscadores). Para no saturar el correo, se manda como máximo un aviso de cada tipo por mascota cada 30 minutos. Quien encuentra a la mascota también tiene un botón de WhatsApp con el mensaje ya escrito, dirigido al equipo o, si la familia pidió mostrar su contacto, a ella.

Al marcar una mascota como extraviada, o cuando aparece, el equipo recibe un aviso. Si la familia lo autoriza, también se publica en el grupo de `TELEGRAM_CHAT_DIFUSION`.

Para el bot de Telegram: crear un bot con @BotFather (da el token), agregarlo al grupo del equipo, mandar un mensaje en el grupo y abrir `https://api.telegram.org/bot<TOKEN>/getUpdates` para leer el `chat.id` del grupo.

El `Procfile` aplica las migraciones en cada despliegue. Cuando el dominio propio esté listo, se agrega con `heroku domains:add`, se actualizan `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` y `SITE_URL`, y solo entonces se imprimen las placas definitivas.
