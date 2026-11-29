import logging
import time
import uuid
from datetime import datetime, timedelta

from sqlalchemy import Integer, cast, func, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.identidad_client import client as identidad_client
from app.models.acceso import Acceso
from app.models.enums import AccionAuditoria, EstadoVerificacion, RolUsuario, TipoAcceso
from app.parqueadero_client import client as parqueadero_client
from app.schemas.acceso import AccesoEntradaCreate
from app.services import auditoria_service
from app.services.auditoria_service import COLOMBIA

logger = logging.getLogger(__name__)

# Intentos de la compensacion del cupo y espera antes de cada reintento (segundos).
INTENTOS_COMPENSACION = 3
ESPERAS_COMPENSACION = (0.5, 1.0)

# Tiempo tras su ultima salida en que una moto de visitante vuelve sin nueva autorizacion (RN-03).
VENTANA_REINGRESO_VISITANTE = timedelta(hours=1)


class AccesoNoEncontradoOYaCerradoError(Exception):
    """No existe un acceso abierto con ese id (o ya se le registro la salida)."""


class VehiculoNoVerificadoError(Exception):
    """El vehiculo o su propietario aun no estan aprobados por el administrador."""


class UsuarioNoEncontradoError(Exception):
    """El conductor o quien autoriza el ingreso no existe en el servicio de identidad."""


class AutorizadorNoValidoError(Exception):
    """Quien autoriza el ingreso no es un vigilante o administrador activo (RN-03)."""


class VehiculoYaAdentroError(Exception):
    """El vehiculo ya tiene un acceso abierto: no puede entrar otra vez sin haber salido."""


class ParqueaderoCerradoError(Exception):
    """Con el parqueadero cerrado (fuera de horario o domingo) no se registran entradas (RN-11)."""


class OtraMotoDelDuenoAdentroError(Exception):
    """El dueno ya tiene otra moto adentro: solo una a la vez (RN-12)."""


class VisitanteSinAutorizacionError(Exception):
    """La moto de visitante vuelve sin autorizacion y su ultima salida no le da para reingresar (RN-03)."""


class ElectricaSoloNormalError(Exception):
    """La moto electrica es de un estudiante: no entra como visitante."""


# La moto en mensajes y logs: su placa o «moto eléctrica <serial>».
def describir_moto(placa: str | None, numero_serie: str | None) -> str:
    return placa if placa is not None else f"moto eléctrica {numero_serie}"


# La moto como se nombra en el log: «la moto ABC12D» o «la moto eléctrica EB-...».
def _en_el_log(acceso: Acceso) -> str:
    descripcion = describir_moto(acceso.placa, acceso.numero_serie)
    return f"la {descripcion}" if acceso.es_electrica else f"la moto {descripcion}"


# Nombre del indice que impide dos accesos abiertos del mismo vehiculo.
INDICE_ACCESO_ACTIVO = "uq_accesos_vehiculo_activo"

# Roles que pueden autorizar una entrada (RN-03).
ROLES_QUE_AUTORIZAN = (RolUsuario.VIGILANTE.value, RolUsuario.ADMIN.value)


# Hora actual en Colombia; unico punto que los tests fijan con monkeypatch.
def ahora_en_colombia() -> datetime:
    return datetime.now(COLOMBIA)


# weekday() del domingo.
DOMINGO = 6


# Abierto de lunes a sabado, de HORARIO_APERTURA a HORARIO_CIERRE (el cierre ya cuenta como cerrado); domingo, cerrado.
def parqueadero_abierto(ahora: datetime) -> bool:
    if not settings.HORARIO_RESTRINGIDO:
        return True
    # El dia y la hora salen del mismo momento en Colombia: el sabado a las 21:00 ya es domingo en UTC.
    local = ahora.astimezone(COLOMBIA)
    if local.weekday() == DOMINGO:
        return False
    return settings.HORARIO_APERTURA <= local.time() < settings.HORARIO_CIERRE


# Registra la entrada de un vehiculo: valida, ocupa el cupo y guarda el acceso.
def registrar_entrada(db: Session, datos: AccesoEntradaCreate, realizado_por_id: uuid.UUID) -> Acceso:
    """RN-01 + RN-03: ocupa el cupo en el servicio de parqueadero y crea el acceso junto con su
    traza de auditoria.

    El cupo y el acceso viven en bases de datos distintas, asi que no hay una transaccion que
    cubra los dos. Primero se ocupa el cupo (si no hay, el servicio lo rechaza y no se crea
    nada); si despues falla la creacion del acceso, se compensa liberando el cupo.

    El vehiculo y los usuarios se consultan al servicio de identidad: si no responde, la
    entrada se rechaza (identidad_client.IdentidadNoDisponibleError) porque no se puede
    comprobar nada. Un vehiculo que no existe, que no esta verificado o que ya esta adentro se
    rechaza antes de tocar el cupo. Si dos entradas simultaneas pasan esa comprobacion, el
    indice unico de acceso activo rechaza la segunda.

    Con el parqueadero cerrado, fuera de horario o en domingo (RN-11), se rechaza antes de todo:
    no se consulta a identidad ni se toca el cupo.

    Una moto con dueno no entra si otra moto suya sigue adentro (RN-12); un bloqueo por dueno
    hasta el commit impide que dos motos suyas entren a la vez.

    Una moto sin dueno que llega como entrada normal solo vuelve si salio como visitante dentro
    de la ultima hora (RN-03): el acceso se guarda como visitante con la autorizacion anterior.
    """
    # 0. Fuera de horario y los domingos no entra nadie, sea normal o visitante (RN-11).
    if not parqueadero_abierto(ahora_en_colombia()):
        raise ParqueaderoCerradoError(
            f"El parqueadero está cerrado: las entradas se registran de lunes a sábado, "
            f"de {settings.HORARIO_APERTURA:%H:%M} a {settings.HORARIO_CIERRE:%H:%M}"
        )

    # 1. Pregunta a identidad por el vehiculo y valida que pueda entrar.
    vehiculo = identidad_client.obtener_vehiculo(datos.vehiculo_id)
    if vehiculo.es_electrica and datos.tipo_acceso != TipoAcceso.NORMAL:
        raise ElectricaSoloNormalError(
            "La moto eléctrica solo entra como acceso normal: es de un estudiante registrado"
        )
    _exigir_vehiculo_verificado(vehiculo, datos.tipo_acceso)
    _exigir_usuarios_existentes(datos)
    # Con dueno, sus entradas van de una en una hasta el commit o el rollback (RN-12).
    if vehiculo.propietario_id is not None:
        _bloquear_entradas_del_dueno(db, vehiculo.propietario_id)
    if _tiene_acceso_activo(db, datos.vehiculo_id):
        raise VehiculoYaAdentroError("El vehiculo ya tiene un acceso activo")
    if vehiculo.propietario_id is not None:
        _exigir_ninguna_otra_moto_adentro(db, vehiculo)
    # Moto sin dueno con entrada normal: solo vuelve dentro de la ventana, con la autorizacion anterior (RN-03).
    reingreso_de = None
    if vehiculo.propietario_id is None and datos.tipo_acceso == TipoAcceso.NORMAL:
        anterior = _visitante_que_vuelve(db, datos.vehiculo_id)
        datos = datos.model_copy(
            update={
                "tipo_acceso": TipoAcceso.VISITANTE,
                "autorizado_por_id": anterior.autorizado_por_id,
                "justificacion": anterior.justificacion,
            }
        )
        reingreso_de = anterior.id

    # 2. Pide al servicio de parqueadero que ocupe el cupo.
    parqueadero_client.ocupar_cupo(datos.zona_id, datos.espacio_id)

    # 3. Guarda el acceso y su auditoria; si algo falla, devuelve el cupo.
    try:
        acceso = Acceso(
            vehiculo_id=datos.vehiculo_id,
            placa=vehiculo.placa,
            es_electrica=vehiculo.es_electrica,
            numero_serie=vehiculo.numero_serie,
            usuario_id=datos.usuario_id,
            zona_id=datos.zona_id,
            espacio_id=datos.espacio_id,
            tipo_acceso=datos.tipo_acceso,
            autorizado_por_id=datos.autorizado_por_id,
            justificacion=datos.justificacion,
            placa_detectada_por_alpr=datos.placa_detectada_por_alpr,
            confianza_alpr=datos.confianza_alpr,
        )
        db.add(acceso)
        db.flush()

        auditoria_service.registrar_auditoria(
            db,
            tabla_afectada="accesos",
            registro_id=acceso.id,
            accion=AccionAuditoria.CREACION,
            realizado_por_id=realizado_por_id,
            valores_nuevos={
                "zona_id": str(datos.zona_id),
                "vehiculo_id": str(datos.vehiculo_id),
                "tipo_acceso": datos.tipo_acceso.value,
                **({"reingreso_de": str(reingreso_de)} if reingreso_de else {}),
            },
        )

        db.commit()
    except IntegrityError as exc:
        db.rollback()
        _compensar(parqueadero_client.liberar_cupo, datos.zona_id, datos.espacio_id)
        diag = getattr(exc.orig, "diag", None)
        if getattr(diag, "constraint_name", None) == INDICE_ACCESO_ACTIVO:
            raise VehiculoYaAdentroError("El vehiculo ya tiene un acceso activo") from exc
        raise
    except Exception:
        db.rollback()
        _compensar(parqueadero_client.liberar_cupo, datos.zona_id, datos.espacio_id)
        raise

    db.refresh(acceso)
    logger.info("Accesos: entrada registrada de %s (%s)", _en_el_log(acceso), acceso.tipo_acceso.value)
    return acceso


# Rechaza la entrada normal si el dueno esta dado de baja o si el vehiculo o su dueno no estan aprobados.
def _exigir_vehiculo_verificado(vehiculo: identidad_client.VehiculoIdentidad, tipo_acceso: TipoAcceso) -> None:
    """Un acceso normal exige vehiculo y propietario aprobados por el administrador y un
    propietario activo (RN-03); el visitante ya pasa por su propio flujo de autorizacion +
    justificacion."""
    if tipo_acceso != TipoAcceso.NORMAL:
        return
    if vehiculo.propietario_id is not None and not vehiculo.propietario_activo:
        raise VehiculoNoVerificadoError("El propietario de la moto esta dado de baja")
    aprobado = EstadoVerificacion.APROBADO.value
    if vehiculo.estado_verificacion != aprobado or (
        vehiculo.propietario_id is not None and vehiculo.propietario_estado_verificacion != aprobado
    ):
        raise VehiculoNoVerificadoError(
            "El vehiculo o su propietario aun no estan verificados por el administrador"
        )


# Comprueba en identidad que el conductor exista y que quien autoriza pueda hacerlo.
def _exigir_usuarios_existentes(datos: AccesoEntradaCreate) -> None:
    """El conductor solo debe existir en identidad (no importa si esta activo); quien autoriza
    debe existir, tener rol de vigilante o administrador y estar activo (RN-03)."""
    if datos.usuario_id is not None:
        if datos.usuario_id not in identidad_client.usuarios_existentes([datos.usuario_id]):
            raise UsuarioNoEncontradoError("El conductor (usuario_id) no existe")
    if datos.autorizado_por_id is None:
        return
    autorizador = identidad_client.obtener_usuario(datos.autorizado_por_id)
    if autorizador is None:
        raise UsuarioNoEncontradoError("Quien autoriza (autorizado_por_id) no existe")
    if autorizador.rol not in ROLES_QUE_AUTORIZAN or not autorizador.activo:
        raise AutorizadorNoValidoError("Quien autoriza debe ser un vigilante o administrador activo")


# Bloqueo de la transaccion por dueno (clave sacada de su id); lo suelta el commit o el rollback.
def _bloquear_entradas_del_dueno(db: Session, propietario_id: uuid.UUID) -> None:
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:clave, 0))"), {"clave": str(propietario_id)})


# Rechaza la entrada si otra moto del mismo dueno sigue adentro (RN-12); identidad dice cuales son suyas.
def _exigir_ninguna_otra_moto_adentro(db: Session, vehiculo: identidad_client.VehiculoIdentidad) -> None:
    otras = [i for i in identidad_client.vehiculos_de_usuario(vehiculo.propietario_id) if i != vehiculo.id]
    abiertos = accesos_abiertos_de_vehiculos(db, otras)
    if abiertos:
        otra = describir_moto(abiertos[0].placa, abiertos[0].numero_serie)
        raise OtraMotoDelDuenoAdentroError(f"El dueno ya tiene otra moto adentro ({otra})")


# Ultimo acceso cerrado de la moto si fue de visitante y salio dentro de la ventana; si no, el 409 de RN-03.
def _visitante_que_vuelve(db: Session, vehiculo_id: uuid.UUID) -> Acceso:
    fila = (
        db.query(Acceso, (Acceso.fecha_hora_salida >= func.now() - VENTANA_REINGRESO_VISITANTE).label("a_tiempo"))
        .filter(Acceso.vehiculo_id == vehiculo_id, Acceso.fecha_hora_salida.is_not(None))
        .order_by(Acceso.fecha_hora_salida.desc())
        .first()
    )
    if fila is None or fila.Acceso.tipo_acceso != TipoAcceso.VISITANTE or not fila.a_tiempo:
        raise VisitanteSinAutorizacionError(
            "La moto de visitante necesita una nueva autorizacion: "
            "salio hace mas de 1 hora o no tiene una autorizacion previa"
        )
    return fila.Acceso


# Dice si el vehiculo ya esta adentro (tiene un acceso sin salida).
def _tiene_acceso_activo(db: Session, vehiculo_id: uuid.UUID) -> bool:
    return (
        db.query(Acceso.id)
        .filter(Acceso.vehiculo_id == vehiculo_id, Acceso.fecha_hora_salida.is_(None))
        .first()
        is not None
    )


# Acceso abierto de la moto electrica con ese serial: sin espacios, en mayusculas y sin contar guiones.
def acceso_abierto_por_serie(db: Session, numero_serie: str) -> Acceso | None:
    buscado = "".join(numero_serie.split()).upper().replace("-", "")
    return (
        db.query(Acceso)
        .filter(func.replace(Acceso.numero_serie, "-", "") == buscado, Acceso.fecha_hora_salida.is_(None))
        .first()
    )


# Accesos abiertos de esos vehiculos, por hora de entrada; sin ids no consulta (son pocos: .in_ vale).
def accesos_abiertos_de_vehiculos(db: Session, vehiculo_ids: list[uuid.UUID]) -> list[Acceso]:
    if not vehiculo_ids:
        return []
    return (
        db.query(Acceso)
        .filter(Acceso.vehiculo_id.in_(vehiculo_ids), Acceso.fecha_hora_salida.is_(None))
        .order_by(Acceso.fecha_hora_entrada)
        .all()
    )


# Registra la salida: cierra el acceso, calcula la duracion y libera el cupo.
def registrar_salida(db: Session, acceso_id: uuid.UUID, realizado_por_id: uuid.UUID) -> Acceso:
    """RN-02: cierra el acceso (fecha/duracion) y libera el cupo en el servicio de parqueadero.
    El UPDATE condicional (``WHERE fecha_hora_salida IS NULL``) hace que una segunda llamada
    sobre el mismo acceso sea un no-op idempotente en vez de un doble conteo.

    El cupo se libera antes de confirmar la salida: si el servicio de parqueadero falla, la
    salida se revierte y el acceso sigue abierto; si falla la confirmacion, se compensa
    volviendo a ocupar el cupo.
    """
    # 1. Cierra el acceso solo si sigue abierto.
    resultado = db.execute(
        update(Acceso)
        .where(Acceso.id == acceso_id, Acceso.fecha_hora_salida.is_(None))
        .values(
            fecha_hora_salida=func.now(),
            duracion_minutos=cast(
                func.extract("epoch", func.now() - Acceso.fecha_hora_entrada) / 60, Integer
            ),
        )
        .returning(Acceso)
    )
    acceso = resultado.scalar_one_or_none()
    if acceso is None:
        raise AccesoNoEncontradoOYaCerradoError(f"El acceso {acceso_id} no existe o ya fue cerrado")
    zona_id, espacio_id = acceso.zona_id, acceso.espacio_id

    # 2. Libera el cupo en el servicio de parqueadero.
    try:
        parqueadero_client.liberar_cupo(zona_id, espacio_id)
    except Exception:
        db.rollback()
        raise

    # 3. Guarda la auditoria; si falla, vuelve a ocupar el cupo.
    try:
        auditoria_service.registrar_auditoria(
            db,
            tabla_afectada="accesos",
            registro_id=acceso.id,
            accion=AccionAuditoria.ACTUALIZACION,
            realizado_por_id=realizado_por_id,
            valores_nuevos={
                "fecha_hora_salida": acceso.fecha_hora_salida.isoformat(),
                "duracion_minutos": acceso.duracion_minutos,
            },
        )
        db.commit()
    except Exception:
        db.rollback()
        _compensar(parqueadero_client.ocupar_cupo, zona_id, espacio_id)
        raise

    db.refresh(acceso)
    logger.info("Accesos: salida registrada de %s tras %s min", _en_el_log(acceso), acceso.duracion_minutos)
    return acceso


# Deshace el cambio de cupo cuando algo fallo despues; reintenta solo si parqueadero no responde.
def _compensar(accion, zona_id: uuid.UUID, espacio_id: uuid.UUID | None) -> None:
    """Deshace el movimiento de cupo ya hecho en el servicio de parqueadero. Repetirlo no cuenta
    doble: ocupar un puesto ya ocupado da 409 y liberar uno ya libre no suma cupo. Si parqueadero no
    responde, reintenta hasta INTENTOS_COMPENSACION veces; si aun asi falla, se deja registro para
    corregir el contador a mano."""
    for intento in range(1, INTENTOS_COMPENSACION + 1):
        try:
            accion(zona_id, espacio_id)
            return
        except parqueadero_client.ParqueaderoNoDisponibleError:
            if intento == INTENTOS_COMPENSACION:
                logger.exception(
                    "No se pudo compensar el cupo de la zona %s (espacio %s) tras %s intentos: el contador quedo desfasado",
                    zona_id,
                    espacio_id,
                    intento,
                )
                return
            time.sleep(ESPERAS_COMPENSACION[intento - 1])
        except parqueadero_client.CupoNoDisponibleError:
            # 409: el puesto ya estaba tomado o un intento anterior si se aplico; repetir no ayuda
            logger.warning(
                "Parqueadero rechazo la compensacion del cupo de la zona %s (espacio %s) con 409: revisar el contador",
                zona_id,
                espacio_id,
            )
            return
        except Exception:
            logger.exception(
                "No se pudo compensar el cupo de la zona %s (espacio %s): el contador quedo desfasado",
                zona_id,
                espacio_id,
            )
            return
