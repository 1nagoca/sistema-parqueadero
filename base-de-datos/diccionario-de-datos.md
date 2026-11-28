# Diccionario de datos — Parqueadero UFPS

Motor: PostgreSQL 16. Las llaves primarias son `uuid` generados con `gen_random_uuid()`. Todas las fechas son `timestamptz`.

Hay **una base de datos por microservicio**:

| Base de datos | Servicio | Tablas | Migraciones |
|---|---|---|---|
| `parqueadero_identidad` | `backend-identidad` | `usuarios`, `vehiculos`, `documentos`, `auditoria_identidad` | `backend-identidad/alembic/versions` (0001 a 0003) |
| `parqueadero` | `backend-accesos` | `accesos`, `auditoria_accesos` | `backend-accesos/alembic/versions` (0001 a 0007) |
| `parqueadero_zonas` | `backend-parqueadero` | `zonas`, `espacios`, `mantenimientos`, `auditoria_parqueadero` | `backend-parqueadero/alembic/versions` (0001 a 0005) |

Entre bases no hay llaves foráneas. `accesos` y `auditoria_accesos` guardan identificadores de vehículos y usuarios (base de identidad) y de zonas y espacios (base de parqueadero); la consistencia la cuida el código.

## Resumen de tablas

| Tabla | Base | Propósito |
|---|---|---|
| `usuarios` | `parqueadero_identidad` | Personas del sistema (estudiantes, vigilantes y administradores) |
| `vehiculos` | `parqueadero_identidad` | Vehículos registrados, de un usuario o de un visitante |
| `documentos` | `parqueadero_identidad` | Archivos de soporte para verificar estudiantes y vehículos |
| `auditoria_identidad` | `parqueadero_identidad` | Bitácora de verificaciones (solo se agrega, nunca se modifica ni se borra) |
| `accesos` | `parqueadero` | Entradas y salidas de vehículos |
| `auditoria_accesos` | `parqueadero` | Bitácora de accesos (solo se agrega, nunca se modifica ni se borra) |
| `zonas` | `parqueadero_zonas` | Zonas del parqueadero y sus cupos en tiempo real |
| `espacios` | `parqueadero_zonas` | Puestos individuales dentro de una zona |
| `mantenimientos` | `parqueadero_zonas` | Bitácora de los puestos que están en mantenimiento ahora |
| `auditoria_parqueadero` | `parqueadero_zonas` | Bitácora del mantenimiento de puestos (solo se agrega, nunca se modifica ni se borra) |

## Relaciones

Llaves foráneas, siempre dentro de una misma base:

| Origen | Destino | Cardinalidad | Al borrar |
|---|---|---|---|
| `vehiculos.usuario_id` | `usuarios.id` | muchos a uno (opcional si es visitante) | RESTRICT |
| `documentos.usuario_id` | `usuarios.id` | muchos a uno | CASCADE |
| `documentos.vehiculo_id` | `vehiculos.id` | muchos a uno (opcional) | CASCADE |
| `auditoria_identidad.realizado_por_id` | `usuarios.id` | muchos a uno | RESTRICT |
| `espacios.zona_id` | `zonas.id` | muchos a uno | RESTRICT |
| `mantenimientos.espacio_id` | `espacios.id` | uno a uno (opcional: solo mientras dura el mantenimiento) | RESTRICT |

Referencias a otra base, sin llave foránea:

| Origen | Destino | Cardinalidad |
|---|---|---|
| `accesos.vehiculo_id` | `vehiculos.id` (identidad) | muchos a uno |
| `accesos.usuario_id` | `usuarios.id` (identidad) | muchos a uno (opcional) |
| `accesos.autorizado_por_id` | `usuarios.id` (identidad) | muchos a uno (opcional) |
| `auditoria_accesos.realizado_por_id` | `usuarios.id` (identidad) | muchos a uno |
| `accesos.zona_id` | `zonas.id` (parqueadero) | muchos a uno |
| `accesos.espacio_id` | `espacios.id` (parqueadero) | muchos a uno (opcional) |
| `mantenimientos.iniciado_por_id` | `usuarios.id` (identidad) | muchos a uno |
| `auditoria_parqueadero.realizado_por_id` | `usuarios.id` (identidad) | muchos a uno |

## Base `parqueadero_identidad`

### usuarios

| Columna | Tipo | Nulo | Por defecto | Descripción |
|---|---|---|---|---|
| `id` | uuid | No | `gen_random_uuid()` | PK |
| `nombre_completo` | varchar(150) | No | | Nombre y apellidos |
| `correo_institucional` | varchar(150) | No | | Único; sirve para iniciar sesión |
| `documento_identidad` | varchar(30) | No | | Único |
| `telefono` | varchar(20) | Sí | | |
| `rol` | `usuario_rol_enum` | No | | estudiante, docente, administrativo, vigilante, admin; solo se usan estudiante, vigilante y admin (RN-07) |
| `hashed_password` | varchar(255) | No | | Contraseña cifrada con bcrypt, nunca en texto plano |
| `universidad` | varchar(150) | Sí | | Universidad declarada en el autorregistro |
| `estado_verificacion` | `verificacion_estado_enum` | No | `aprobado` | pendiente, aprobado, rechazado |
| `motivo_rechazo` | text | Sí | | Razón si fue rechazado |
| `consentimiento_datos_en` | timestamptz | Sí | | Cuándo aceptó el tratamiento de datos |
| `activo` | boolean | No | `true` | Permite deshabilitar sin borrar |
| `creado_en` | timestamptz | No | `now()` | |
| `actualizado_en` | timestamptz | No | `now()` | |

### vehiculos

| Columna | Tipo | Nulo | Por defecto | Descripción |
|---|---|---|---|---|
| `id` | uuid | No | `gen_random_uuid()` | PK |
| `placa` | varchar(10) | Sí | | Única, siempre en mayúsculas; vacía solo en la moto eléctrica |
| `tipo_vehiculo` | `vehiculo_tipo_enum` | No | | carro, moto, bicicleta, otro; la API solo acepta moto (RN-05) |
| `marca` | varchar(50) | Sí | | |
| `modelo` | varchar(50) | Sí | | |
| `color` | varchar(30) | Sí | | |
| `usuario_id` | uuid | Sí | | FK a `usuarios`; dueño del vehículo |
| `es_visitante` | boolean | No | `false` | Vehículo de visitante sin dueño registrado |
| `es_electrica` | boolean | No | `false` | Moto eléctrica liviana sin placa, que se identifica por su número de serie; solo de estudiantes |
| `numero_serie` | varchar(17) | Sí | | Serial o VIN de fábrica de la eléctrica, sin espacios y en mayúsculas; único sin contar guiones |
| `estado_verificacion` | `verificacion_estado_enum` | No | `aprobado` | |
| `motivo_rechazo` | text | Sí | | |
| `creado_en` | timestamptz | No | `now()` | |

Restricciones: `ck_vehiculos_placa_mayusculas` (placa = upper(placa)); `ck_vehiculos_propietario_o_visitante` (tiene dueño o es visitante); `ck_vehiculos_placa_o_numero_serie` (la normal tiene placa y no serial; la eléctrica, serial y no placa); `ck_vehiculos_electrica_solo_estudiante` (la eléctrica tiene dueño y no es de visitante); `ck_vehiculos_numero_serie_mayusculas` (numero_serie = upper(numero_serie)). Índice en `usuario_id` e índice único `uq_vehiculos_numero_serie` sobre `replace(numero_serie, '-', '')` donde `numero_serie` no es NULL (así `EB2024-00871` y `EB202400871` chocan).

### documentos

| Columna | Tipo | Nulo | Por defecto | Descripción |
|---|---|---|---|---|
| `id` | uuid | No | `gen_random_uuid()` | PK |
| `usuario_id` | uuid | No | | FK a `usuarios`; quien subió el archivo |
| `vehiculo_id` | uuid | Sí | | FK a `vehiculos`; vacío solo para el carnet |
| `tipo` | `documento_tipo_enum` | No | | carnet, foto_placa, tarjeta_propiedad, foto_serial (foto del serial de la eléctrica) |
| `ruta_archivo` | varchar(255) | No | | Ruta en el volumen privado `identidad_uploads` |
| `content_type` | varchar(50) | No | | Tipo MIME |
| `tamano_bytes` | integer | No | | |
| `creado_en` | timestamptz | No | `now()` | |

Restricción: `ck_documentos_vehiculo_segun_tipo` (el carnet no lleva vehículo; los demás sí). Índices en `usuario_id` y `vehiculo_id`. Los archivos son datos personales y nunca se sirven como estáticos.

### auditoria_identidad

Bitácora de aprobar o rechazar usuarios y vehículos. Tabla **append-only**: no se actualiza ni se borra. El rol de la app, `parqueadero_app`, no tiene `UPDATE` ni `DELETE` sobre ella (migración 0003; ver «Roles y permisos» más abajo).

| Columna | Tipo | Nulo | Por defecto | Descripción |
|---|---|---|---|---|
| `id` | uuid | No | `gen_random_uuid()` | PK |
| `tabla_afectada` | varchar(50) | No | | Tabla que cambió (`usuarios` o `vehiculos`) |
| `registro_id` | uuid | No | | Registro que cambió |
| `accion` | `auditoria_accion_enum` | No | | creacion, actualizacion, eliminacion |
| `valores_anteriores` | jsonb | Sí | | |
| `valores_nuevos` | jsonb | Sí | | |
| `realizado_por_id` | uuid | No | | FK a `usuarios`; el administrador que decidió |
| `motivo` | text | Sí | | Motivo del rechazo |
| `fecha_hora` | timestamptz | No | `now()` | |
| `ip_origen` | varchar(45) | Sí | | IPv4 o IPv6 |

Índices en `fecha_hora` y en `(tabla_afectada, registro_id)`.

### Roles y permisos

La migración 0003 (`0003_rol_de_la_app`) (seguridad S3b) separa al dueño de la base del rol con el que entra la app, igual que en accesos:

| Rol | Quién lo usa | Permisos |
|-----|--------------|----------|
| `parqueadero` (`POSTGRES_USER`) | Migraciones de Alembic (`DATABASE_URL_MIGRACIONES`) | Dueño de las tablas y superusuario de la instancia |
| `parqueadero_app` | `backend-identidad` (`DATABASE_URL`) | `LOGIN`, sin superusuario, sin `CREATEDB` ni `CREATEROLE`; su contraseña es `POSTGRES_APP_PASSWORD` |

| Tabla | `SELECT` | `INSERT` | `UPDATE` | `DELETE` |
|-------|----------|----------|----------|----------|
| `usuarios` | Sí | Sí | Sí | Sí (la app no borra usuarios: la baja es desactivar) |
| `vehiculos` | Sí | Sí | Sí | Sí (la app no borra vehículos) |
| `documentos` | Sí | Sí | Sí | Sí: al reenviar o dar de baja se retira el documento anterior |
| `auditoria_identidad` | Sí | Sí | No | No |
| `alembic_version` | Sí | No | No | No |

La bitácora solo se agrega y la app no cambia la versión de las migraciones. Las tablas que cree el dueño más adelante dan los cuatro permisos al rol por defecto (`ALTER DEFAULT PRIVILEGES`). El rol se crea en esta instancia de Postgres (cada base vive en su contenedor) con el verificador SCRAM-SHA-256, y el downgrade quita los permisos sin borrarlo.

## Base `parqueadero` (accesos)

### accesos

| Columna | Tipo | Nulo | Por defecto | Descripción |
|---|---|---|---|---|
| `id` | uuid | No | `gen_random_uuid()` | PK |
| `vehiculo_id` | uuid | No | | Id del vehículo en la base de identidad (sin FK) |
| `placa` | varchar(10) | Sí | | Copia de la placa al registrar la entrada, en mayúsculas; vacía solo en la moto eléctrica |
| `es_electrica` | boolean | No | `false` | Copia de identidad: moto eléctrica sin placa (solo entra como acceso normal) |
| `numero_serie` | varchar(17) | Sí | | Copia del número de serie de la eléctrica, en mayúsculas |
| `usuario_id` | uuid | Sí | | Id de quien ingresa, en la base de identidad (sin FK) |
| `zona_id` | uuid | No | | Id de la zona en la base `parqueadero_zonas` (sin FK) |
| `espacio_id` | uuid | Sí | | Id del espacio en la base `parqueadero_zonas` (sin FK) |
| `tipo_acceso` | `acceso_tipo_enum` | No | `normal` | normal, visitante |
| `fecha_hora_entrada` | timestamptz | No | `now()` | |
| `fecha_hora_salida` | timestamptz | Sí | | Nula mientras el vehículo sigue dentro |
| `duracion_minutos` | integer | Sí | | Se calcula al registrar la salida |
| `autorizado_por_id` | uuid | Sí | | Id de quien autorizó al visitante, en la base de identidad (sin FK) |
| `justificacion` | text | Sí | | Motivo del acceso de visitante |
| `placa_detectada_por_alpr` | boolean | No | `false` | La placa se leyó automáticamente |
| `confianza_alpr` | numeric(5,2) | Sí | | Confianza de la lectura de placa |
| `creado_en` | timestamptz | No | `now()` | |

Restricciones: `ck_accesos_placa_mayusculas` (placa = upper(placa)); `ck_accesos_salida_posterior_entrada`; `ck_accesos_visitante_requiere_autorizacion` (un visitante exige `autorizado_por_id` y justificación); `ck_accesos_placa_o_numero_serie` (con placa y sin serial, o eléctrica con serial y sin placa); `ck_accesos_numero_serie_mayusculas`; `ck_accesos_electrica_solo_normal` (la eléctrica nunca entra como visitante); índice único parcial `uq_accesos_vehiculo_activo` (un vehículo no puede tener dos accesos sin salida). Índices en `usuario_id` y `zona_id`.

La placa (o el número de serie de la eléctrica) se guarda aquí para que la lista de vehículos adentro, la búsqueda por placa o por serial y las salidas funcionen aunque el servicio de identidad no responda.

### auditoria_accesos

Bitácora de entradas y salidas. Tabla **append-only**: no se actualiza ni se borra. El rol de la app, `parqueadero_app`, no tiene `UPDATE` ni `DELETE` sobre ella (migración 0007; ver «Roles y permisos» más abajo). Conserva las trazas de verificación anteriores a la separación de identidad.

| Columna | Tipo | Nulo | Por defecto | Descripción |
|---|---|---|---|---|
| `id` | uuid | No | `gen_random_uuid()` | PK |
| `tabla_afectada` | varchar(50) | No | | Tabla que cambió |
| `registro_id` | uuid | No | | Registro que cambió |
| `accion` | `auditoria_accion_enum` | No | | creacion, actualizacion, eliminacion |
| `valores_anteriores` | jsonb | Sí | | |
| `valores_nuevos` | jsonb | Sí | | |
| `realizado_por_id` | uuid | No | | Id del usuario en la base de identidad (sin FK) |
| `motivo` | text | Sí | | |
| `fecha_hora` | timestamptz | No | `now()` | |
| `ip_origen` | varchar(45) | Sí | | IPv4 o IPv6 |

Índices en `fecha_hora` y en `(tabla_afectada, registro_id)`.

### Roles y permisos

La migración 0007 (`0007_rol_de_la_app`, seguridad S3a) separa al dueño de la base del rol con el que entra la app:

| Rol | Quién lo usa | Permisos |
|-----|--------------|----------|
| `parqueadero` (`POSTGRES_USER`) | Migraciones de Alembic (`DATABASE_URL_MIGRACIONES`) y el cierre de semestre (`python -m app.db.cierre_semestre`) | Dueño de las tablas y superusuario de la instancia |
| `parqueadero_app` | `backend-accesos` (`DATABASE_URL`) | `LOGIN`, sin superusuario, sin `CREATEDB` ni `CREATEROLE`; su contraseña es `POSTGRES_APP_PASSWORD` |

| Tabla | `SELECT` | `INSERT` | `UPDATE` | `DELETE` |
|-------|----------|----------|----------|----------|
| `accesos` | Sí | Sí | Sí (la salida fija `fecha_hora_salida`) | No: solo el cierre de semestre, con el dueño |
| `auditoria_accesos` | Sí | Sí | No | No: solo el cierre de semestre, con el dueño |
| `alembic_version` | Sí | No | No | No |

Las tablas y secuencias que cree el dueño más adelante dan `SELECT`, `INSERT`, `UPDATE` y `DELETE` al rol por defecto (`ALTER DEFAULT PRIVILEGES`); si una tabla nueva no debe permitir algo, su migración se lo quita. La migración crea el rol si no existe o le pone la contraseña del `.env` si ya existe, y al servidor solo le manda el verificador SCRAM-SHA-256. El downgrade quita los permisos pero no borra el rol, que es de toda la instancia (también lo usa la base `parqueadero_test`).

## Base `parqueadero_zonas`

### zonas

| Columna | Tipo | Nulo | Por defecto | Descripción |
|---|---|---|---|---|
| `id` | uuid | No | `gen_random_uuid()` | PK |
| `nombre` | varchar(100) | No | | Único |
| `ubicacion_descripcion` | text | Sí | | |
| `capacidad_total` | integer | No | | Mayor que 0 |
| `cupos_disponibles` | integer | No | | Entre 0 y `capacidad_total` |
| `activa` | boolean | No | `true` | |
| `creado_en` | timestamptz | No | `now()` | |
| `actualizado_en` | timestamptz | No | `now()` | |

Restricciones: `ck_zonas_capacidad_positiva`, `ck_zonas_cupos_en_rango`.

### espacios

| Columna | Tipo | Nulo | Por defecto | Descripción |
|---|---|---|---|---|
| `id` | uuid | No | `gen_random_uuid()` | PK |
| `zona_id` | uuid | No | | FK a `zonas` |
| `codigo` | varchar(20) | No | | Código del puesto, único dentro de la zona |
| `estado` | `espacio_estado_enum` | No | `libre` | libre, ocupado, mantenimiento, retirado (fuera del plano de 800: no se lista en `GET /espacios`, no se ocupa ni entra en mantenimiento, pero conserva su código para el historial) |
| `tipo_espacio` | varchar(20) | Sí | | |
| `creado_en` | timestamptz | No | `now()` | |
| `actualizado_en` | timestamptz | No | `now()` | |

Restricciones: único `(zona_id, codigo)`. Índice en `zona_id`.

### mantenimientos

Bitácora de los puestos que están en mantenimiento **ahora**. Al poner un puesto en mantenimiento se agrega su fila (y el puesto pasa a `mantenimiento` y la zona pierde un cupo); al habilitarlo, la fila se borra y todo lo que tenía queda en `auditoria_parqueadero`.

| Columna | Tipo | Nulo | Por defecto | Descripción |
|---|---|---|---|---|
| `id` | uuid | No | `gen_random_uuid()` | PK |
| `espacio_id` | uuid | No | | FK a `espacios`; único |
| `motivo` | varchar(200) | No | | De 3 a 200 caracteres |
| `iniciado_por_id` | uuid | No | | Id del administrador en la base de identidad (sin FK) |
| `inicio` | timestamptz | No | `now()` | |

Restricciones: `uq_mantenimientos_espacio_id`, `fk_mantenimientos_espacio_id` (RESTRICT), `ck_mantenimientos_motivo_largo`.

### auditoria_parqueadero

Bitácora del servicio de parqueadero, con las mismas columnas que `auditoria_accesos`. Tabla **append-only**: no se actualiza ni se borra; el rol de la app, `parqueadero_app`, no tiene `UPDATE` ni `DELETE` sobre ella (migración 0005; ver «Roles y permisos» más abajo). Cada mantenimiento deja dos trazas sobre `espacios` (`registro_id` = id del espacio, acción `actualizacion`): al empezar (libre → mantenimiento, con motivo, inicio y quién lo puso) y al habilitar (mantenimiento → libre, con todo lo de la bitácora más el fin y quién lo habilitó). El downgrade de la migración 0003 se detiene si la tabla tiene trazas.

| Columna | Tipo | Nulo | Por defecto | Descripción |
|---|---|---|---|---|
| `id` | uuid | No | `gen_random_uuid()` | PK |
| `tabla_afectada` | varchar(50) | No | | Tabla que cambió |
| `registro_id` | uuid | No | | Registro que cambió |
| `accion` | `auditoria_accion_enum` | No | | creacion, actualizacion, eliminacion |
| `valores_anteriores` | jsonb | Sí | | |
| `valores_nuevos` | jsonb | Sí | | |
| `realizado_por_id` | uuid | No | | Id del usuario en la base de identidad (sin FK) |
| `motivo` | text | Sí | | |
| `fecha_hora` | timestamptz | No | `now()` | |
| `ip_origen` | varchar(45) | Sí | | IPv4 o IPv6 |

Índices en `fecha_hora` y en `(tabla_afectada, registro_id)`.

### Roles y permisos

La migración 0005 (`0005_rol_de_la_app`) (seguridad S3b) separa al dueño de la base del rol con el que entra la app, igual que en accesos:

| Rol | Quién lo usa | Permisos |
|-----|--------------|----------|
| `parqueadero` (`POSTGRES_USER`) | Migraciones de Alembic (`DATABASE_URL_MIGRACIONES`) | Dueño de las tablas y superusuario de la instancia |
| `parqueadero_app` | `backend-parqueadero` (`DATABASE_URL`) | `LOGIN`, sin superusuario, sin `CREATEDB` ni `CREATEROLE`; su contraseña es `POSTGRES_APP_PASSWORD` |

| Tabla | `SELECT` | `INSERT` | `UPDATE` | `DELETE` |
|-------|----------|----------|----------|----------|
| `zonas` | Sí | Sí | Sí | No: las zonas nunca se borran |
| `espacios` | Sí | Sí | Sí (retirar un puesto es cambiar su estado) | No: los puestos se retiran, no se borran (punto 5) |
| `mantenimientos` | Sí | Sí | Sí | Sí: habilitar un puesto borra su bitácora |
| `auditoria_parqueadero` | Sí | Sí | No | No |
| `alembic_version` | Sí | No | No | No |

La bitácora solo se agrega, zonas y puestos no se borran y la app no cambia la versión de las migraciones. Las tablas que cree el dueño más adelante dan los cuatro permisos al rol por defecto (`ALTER DEFAULT PRIVILEGES`). El rol se crea en esta instancia de Postgres (cada base vive en su contenedor) con el verificador SCRAM-SHA-256, y el downgrade quita los permisos sin borrarlo.

## Enumeraciones

| Enum | Base | Valores |
|---|---|---|
| `usuario_rol_enum` | `parqueadero_identidad` | estudiante, docente, administrativo, vigilante, admin |
| `vehiculo_tipo_enum` | `parqueadero_identidad` | carro, moto, bicicleta, otro |
| `verificacion_estado_enum` | `parqueadero_identidad` | pendiente, aprobado, rechazado |
| `documento_tipo_enum` | `parqueadero_identidad` | carnet, foto_placa, tarjeta_propiedad, foto_serial |
| `auditoria_accion_enum` | `parqueadero_identidad`, `parqueadero` y `parqueadero_zonas` | creacion, actualizacion, eliminacion |
| `acceso_tipo_enum` | `parqueadero` | normal, visitante |
| `espacio_estado_enum` | `parqueadero_zonas` | libre, ocupado, mantenimiento, retirado |
