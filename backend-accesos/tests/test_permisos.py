"""Rol de la aplicacion (seguridad S3a): la app entra como parqueadero_app y no puede borrar
accesos, cambiar ni borrar la bitacora ni escribir en alembic_version; el cierre de semestre, que
si borra, usa la sesion del dueno. Requiere DATABASE_URL / DATABASE_URL_MIGRACIONES en el entorno;
la base de pruebas la prepara conftest."""

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest

if not os.environ.get("DATABASE_URL"):
    pytest.skip("requiere DATABASE_URL de una BD de pruebas", allow_module_level=True)

from psycopg.errors import InsufficientPrivilege  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import ProgrammingError  # noqa: E402

from app.db import cierre_semestre  # noqa: E402
from app.db.session import SessionDueno, SessionLocal  # noqa: E402
from app.identidad_client import client as identidad_client  # noqa: E402

COLOMBIA = timezone(timedelta(hours=-5))


# Crea con la app un acceso cerrado y una traza suya; devuelve el id del acceso.
def _acceso_con_traza(entrada: datetime, salida: datetime) -> uuid.UUID:
    acceso_id = uuid.uuid4()
    with SessionLocal() as db:
        db.execute(
            text(
                "INSERT INTO accesos (id, vehiculo_id, placa, zona_id, espacio_id, fecha_hora_entrada, fecha_hora_salida) "
                "VALUES (:id, :v, 'PER12A', :z, :e, :entrada, :salida)"
            ),
            {"id": acceso_id, "v": uuid.uuid4(), "z": uuid.uuid4(), "e": uuid.uuid4(), "entrada": entrada, "salida": salida},
        )
        db.execute(
            text(
                "INSERT INTO auditoria_accesos (tabla_afectada, registro_id, accion, realizado_por_id, fecha_hora) "
                "VALUES ('accesos', :id, 'creacion', :admin, :entrada)"
            ),
            {"id": acceso_id, "admin": uuid.uuid4(), "entrada": entrada},
        )
        db.commit()
    return acceso_id


# Corre la sentencia con la app y comprueba que Postgres la niega por permisos.
def _negado(sql: str, **parametros) -> None:
    with SessionLocal() as db:
        with pytest.raises(ProgrammingError) as error:
            db.execute(text(sql), parametros)
        db.rollback()
    assert isinstance(error.value.orig, InsufficientPrivilege)


def _ahora():
    return datetime.now(COLOMBIA)


def test_la_app_no_es_la_duena_de_la_base():
    with SessionLocal() as db:
        assert db.execute(text("SELECT current_user")).scalar() == "parqueadero_app"
        assert db.execute(text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")).scalar() is False


def test_la_app_no_cambia_la_bitacora():
    acceso_id = _acceso_con_traza(_ahora() - timedelta(hours=1), _ahora())
    _negado("UPDATE auditoria_accesos SET accion = 'actualizacion' WHERE registro_id = :id", id=acceso_id)


def test_la_app_no_borra_la_bitacora():
    acceso_id = _acceso_con_traza(_ahora() - timedelta(hours=1), _ahora())
    _negado("DELETE FROM auditoria_accesos WHERE registro_id = :id", id=acceso_id)


def test_la_app_no_borra_accesos():
    acceso_id = _acceso_con_traza(_ahora() - timedelta(hours=1), _ahora())
    _negado("DELETE FROM accesos WHERE id = :id", id=acceso_id)


def test_la_app_crea_y_cierra_accesos():
    acceso_id = _acceso_con_traza(_ahora() - timedelta(hours=1), _ahora())
    with SessionLocal() as db:
        cambiadas = db.execute(
            text("UPDATE accesos SET placa = 'PER34B' WHERE id = :id"), {"id": acceso_id}
        ).rowcount
        db.commit()
        assert cambiadas == 1
        assert db.execute(text("SELECT placa FROM accesos WHERE id = :id"), {"id": acceso_id}).scalar() == "PER34B"


def test_la_app_no_escribe_en_alembic_version():
    _negado("INSERT INTO alembic_version (version_num) VALUES ('9999_falsa')")


def test_la_app_no_cambia_la_version_de_las_migraciones():
    _negado("UPDATE alembic_version SET version_num = version_num")


def test_el_cierre_de_semestre_borra_con_la_sesion_del_dueno(monkeypatch, tmp_path, capsys):
    with SessionDueno() as db:
        db.execute(text("TRUNCATE accesos, auditoria_accesos"))
        db.commit()
    admin = uuid.uuid4()
    usuarios = {admin: identidad_client.UsuarioIdentidad(id=admin, rol="admin", activo=True)}
    monkeypatch.setattr(identidad_client, "obtener_usuario", lambda usuario_id: usuarios.get(usuario_id))
    viejo = _acceso_con_traza(datetime(2025, 3, 3, 8, tzinfo=COLOMBIA), datetime(2025, 3, 3, 12, tzinfo=COLOMBIA))

    assert cierre_semestre.main(["--admin-id", str(admin), "--carpeta", str(tmp_path), "--confirmar"]) == 0, capsys.readouterr().err
    with SessionLocal() as db:
        assert db.execute(text("SELECT count(*) FROM accesos WHERE id = :id"), {"id": viejo}).scalar() == 0
        assert db.execute(
            text("SELECT count(*) FROM auditoria_accesos WHERE registro_id = :id"), {"id": viejo}
        ).scalar() == 0
    assert list(tmp_path.glob("*.jsonl.gz"))
