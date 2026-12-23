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
- Contacto alternativo mediante asociación civil.
- Validación de formularios.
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
- Las fotos se guardan en el disco del servidor; en Heroku ese disco no es persistente, así que falta moverlas a almacenamiento de objetos.
- No incluye notificaciones automáticas por correo, SMS o WhatsApp.
- No incluye integración real con una asociación civil externa.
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
| `DJANGO_SERVE_MEDIA` | Sirve `/media/` desde Django; útil mientras no haya almacenamiento externo. |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | Correo SMTP opcional. Sin ellas, los correos salen por consola. |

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

El `Procfile` aplica las migraciones en cada despliegue. Cuando el dominio propio esté listo, se agrega con `heroku domains:add`, se actualizan `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` y `SITE_URL`, y solo entonces se imprimen las placas definitivas.
