<p align="center"><img src="assets/cover.svg" width="100%" alt="Taaz GitHub Launcher — Tus proyectos. En marcha." /></p>

# Taaz GitHub Launcher

[![Tests](https://github.com/Taaz1234/taaz-github-launcher/actions/workflows/tests.yml/badge.svg)](https://github.com/Taaz1234/taaz-github-launcher/actions/workflows/tests.yml)

**Del repositorio a una aplicación funcionando, con comprobación HTTP y recuperación de versiones.**

Panel privado en español para instalar aplicaciones web desde repositorios públicos de GitHub en un servidor Linux. Python estándar, Git y Docker Compose; sin dependencias Python externas.

## Qué hace

- Descarga una rama o etiqueta y registra el commit exacto.
- Construye el Dockerfile situado en la raíz del repositorio.
- Genera su propia configuración de Docker Compose para una aplicación web.
- Asigna un puerto libre entre 18000 y 18999.
- Mantiene un volumen por aplicación montado en `/data`.
- Comprueba tres respuestas HTTP 2xx consecutivas antes de aceptar la versión.
- Conserva la imagen anterior y permite recuperarla. Si un nuevo despliegue falla, intenta recuperar automáticamente la versión anterior.
- Historial de operaciones, autenticación, sesiones de ocho horas y protección CSRF.
- Excluye sus contenedores de Watchtower y limita cada aplicación a 2 CPU, 1 GiB y 256 procesos.

## Requisitos del repositorio

Repositorio **público**, Dockerfile en la raíz, aplicación escuchando en `0.0.0.0` dentro del contenedor y una ruta HTTP que devuelva 2xx. Copia el contenido de `example-app/` a la raíz de un nuevo repositorio para empezar. El puerto del ejemplo es `8000` y la comprobación `/health`.

No ejecuta el Compose proporcionado por un repositorio ni importa configuraciones Docker arbitrarias. Esta primera versión admite un servicio por proyecto. No incluye repositorios privados, submódulos, Git LFS, dominios, HTTPS público, bases de datos auxiliares ni webhooks. Las actualizaciones son manuales.

## Instalar

Necesitas Linux con Python 3.10+, Git, Docker y Docker Compose. La cuenta del servicio debe poder ejecutar Docker.

```sh
git clone https://github.com/Taaz1234/taaz-github-launcher.git
cd taaz-github-launcher
python3 setup.py
cat data/initial-password.txt
python3 launcher.py
```

Por defecto escucha únicamente en `127.0.0.1:8070`. Para usar una IP privada configura `LAUNCHER_BIND`, `LAUNCHER_APP_BIND` y `LAUNCHER_PUBLIC_HOST` con la IP del servidor antes de arrancarlo. `LAUNCHER_PORT` cambia el puerto del panel y `LAUNCHER_DATA` el directorio persistente. El acceso desde navegador debe usar la dirección configurada.

Ejemplo de unidad systemd (ajusta usuario y rutas):

```ini
[Unit]
Description=Taaz GitHub Launcher
After=network-online.target docker.service
Requires=docker.service
[Service]
User=TU_USUARIO
WorkingDirectory=/ruta/github-launcher
ExecStart=/usr/bin/python3 /ruta/github-launcher/launcher.py
Restart=on-failure
UMask=0077
Environment=LAUNCHER_BIND=127.0.0.1
Environment=LAUNCHER_APP_BIND=127.0.0.1
Environment=LAUNCHER_PUBLIC_HOST=127.0.0.1
[Install]
WantedBy=multi-user.target
```

## Operación y límites

Instala únicamente repositorios de confianza: construir y ejecutar código de terceros tiene implicaciones de seguridad. El panel tiene acceso a Docker y debe mantenerse en una red privada de confianza o detrás de un acceso seguro. El HTTP de esta versión no cifra las credenciales; para acceso remoto usa un túnel SSH a la escucha local. No publiques directamente el panel en Internet.

El rollback recupera la **imagen**, no una copia histórica del volumen. Una migración incompatible de base de datos puede impedirlo. Hay una breve interrupción al recrear el contenedor. No se realizan despliegues simultáneos. Las imágenes y fuentes antiguas se conservan; revisa el espacio disponible. Los mensajes de salida del código descargado no se publican en el historial porque podrían contener secretos. Para diagnosticar un fallo usa Docker en el servidor.

Las variables se guardan en archivos privados del servidor y no se devuelven al navegador. No publiques `data/`: contiene credenciales y configuración. Guarda copias de este directorio y de los volúmenes `tgl-*-data` fuera del disco del servidor.

Si se interrumpe el panel durante una operación, se marca como interrumpida al reiniciar. Inspecciona Docker antes de volver a desplegar. No se elimina ninguna aplicación o volumen automáticamente.

## Pruebas

```sh
python3 -m unittest discover -s tests -v
```

Consulta `VALIDACION.md` para los resultados verificados de esta entrega.

Referencias: [Docker Compose up](https://docs.docker.com/reference/cli/docker/compose/up/) y [servicios Compose](https://docs.docker.com/reference/compose-file/services/).

## Autor

Creado por [Taaz](https://github.com/Taaz1234). Puedes comunicar errores o proponer mejoras en [Issues](https://github.com/Taaz1234/taaz-github-launcher/issues).
