import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.enums import EstadoEspacio
from app.models.espacio import Espacio
from app.models.zona import Zona


class SinCuposDisponiblesError(Exception):
    """La zona no tiene cupos disponibles (RN-01: se prohibe el ingreso)."""


class EspacioNoDisponibleError(Exception):
    """El espacio individual solicitado no esta libre o no es de la zona."""


class ZonaEnCapacidadTotalError(Exception):
    """La zona ya esta en su capacidad total; liberar un cupo mas violaria el CHECK de BD."""


# Resta un cupo a la zona (y ocupa el espacio si se indico).
def ocupar_cupo(db: Session, zona_id: uuid.UUID, espacio_id: uuid.UUID | None) -> Zona:
    """RN-01: decremento atomico del contador de cupos de la zona.

    Usa un UPDATE condicional (``WHERE cupos_disponibles > 0``) en vez de un SELECT ... FOR
    UPDATE + check-then-write: es un solo round-trip y el bloqueo de fila de Postgres hace el
    read-modify-write atomico de forma implicita, sin depender de que el caller recuerde
    bloquear la fila.
    """
    resultado = db.execute(
        update(Zona)
        .where(Zona.id == zona_id, Zona.cupos_disponibles > 0)
        .values(cupos_disponibles=Zona.cupos_disponibles - 1)
        .returning(Zona)
    )
    zona = resultado.scalar_one_or_none()
    if zona is None:
        raise SinCuposDisponiblesError(f"La zona {zona_id} no tiene cupos disponibles")

    # Si se pidio un espacio concreto, lo marca como ocupado (solo si es de esta zona).
    if espacio_id is not None:
        espacio_resultado = db.execute(
            update(Espacio)
            .where(Espacio.id == espacio_id, Espacio.zona_id == zona_id, Espacio.estado == EstadoEspacio.LIBRE)
            .values(estado=EstadoEspacio.OCUPADO)
            .returning(Espacio)
        )
        if espacio_resultado.scalar_one_or_none() is None:
            raise EspacioNoDisponibleError(f"El espacio {espacio_id} no esta libre en esta zona")

    return zona


# Suma un cupo a la zona; con espacio, solo si el puesto pasa de ocupado a libre (liberar dos veces no suma doble). Devuelve la zona y si libero algo.
def liberar_cupo(db: Session, zona_id: uuid.UUID, espacio_id: uuid.UUID | None) -> tuple[Zona, bool]:
    """RN-02: incremento atomico del contador de cupos de la zona. Con espacio se puede repetir sin
    efecto: si el puesto ya no esta ocupado (o no es de esta zona) devuelve la zona sin tocar el
    contador y False; asi accesos puede reintentar la compensacion sin contar el cupo dos veces."""
    if espacio_id is not None:
        # bloquea la zona antes que el puesto, en el mismo orden que ocupar_cupo, para no trabarse con una entrada
        zona = db.execute(select(Zona).where(Zona.id == zona_id).with_for_update()).scalar_one_or_none()
        if zona is None:
            raise ZonaEnCapacidadTotalError(f"La zona {zona_id} ya esta en su capacidad total")
        liberado = db.execute(
            update(Espacio)
            .where(Espacio.id == espacio_id, Espacio.zona_id == zona_id, Espacio.estado == EstadoEspacio.OCUPADO)
            .values(estado=EstadoEspacio.LIBRE)
            .returning(Espacio.id)
        ).scalar_one_or_none()
        if liberado is None:
            return zona, False

    resultado = db.execute(
        update(Zona)
        .where(Zona.id == zona_id, Zona.cupos_disponibles < Zona.capacidad_total)
        .values(cupos_disponibles=Zona.cupos_disponibles + 1)
        .returning(Zona)
    )
    zona = resultado.scalar_one_or_none()
    if zona is None:
        raise ZonaEnCapacidadTotalError(f"La zona {zona_id} ya esta en su capacidad total")
    return zona, True
