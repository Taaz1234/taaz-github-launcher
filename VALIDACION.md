# Validación de la entrega

Verificado el 15 de diciembre de 2026.

- 8 pruebas automatizadas aprobadas tanto en Windows con Python 3.12 como en el servidor Linux con Python 3.14.
- Descarga real de un repositorio público de GitHub mediante el mismo comando Git utilizado por el instalador.
- Construcción real con Docker y despliegue con Docker Compose de la aplicación de ejemplo. Para probar distintas revisiones sin publicar un repositorio, se redirigió únicamente la descarga Git a un repositorio temporal local durante esta prueba.
- Comprobación HTTP de la aplicación desplegada.
- Actualización a un segundo commit.
- Recuperación manual de la primera imagen.
- Conservación de un archivo en el volumen persistente después de actualizar y volver atrás.
- Introducción deliberada de una versión que termina al arrancar: el instalador rechazó la versión y recuperó automáticamente la imagen anterior; se comprobó su respuesta HTTP.
- Autenticación correcta e incorrecta, rechazo de origen ajeno, protección CSRF, validación de entrada y cierre de sesión comprobados sobre el servicio instalado.
- Interfaz abierta en Chrome: acceso con contraseña, formulario y panel comprobados visualmente.
- Servicio systemd activo y habilitado para arrancar automáticamente.

La aplicación, el volumen y las imágenes temporales de la prueba fueron retirados. La prueba no incorporó aplicaciones al panel de producción ni modificó los proyectos existentes.

No se han probado repositorios privados, aplicaciones con varias bases de datos, migraciones de esquema, acceso público por HTTPS ni recuperación tras pérdida de alimentación. No forman parte de las garantías de esta versión.
