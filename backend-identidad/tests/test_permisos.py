"""Rol de la aplicacion en identidad (seguridad S3b): la app entra como parqueadero_app y no puede
cambiar ni borrar la bitacora ni escribir en alembic_version; si crea usuarios y vehiculos y borra
documentos. La migracion 0003 sube, baja, vuelve a subir y falla sin POSTGRES_APP_PASSWORD.
Requiere DATABASE_URL / DATABASE_URL_MIGRACIONES en el entorno; la base de pruebas la prepara conftest."""

import os
import uuid

import pytest

if not os.environ.get("DATABASE_URL"):
    pytest.skip("requiere DATABASE_URL de una BD de pruebas", allow_module_level=True)

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from psycopg.errors import InsufficientPrivilege  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import ProgrammingError  # noqa: E402

from app.core.security import hashear_password  # noqa: E402
from app.db.session import SessionLocal, engine, engine_dueno  # noqa: E402
from app.models.documento import Documento  # noqa: E402
from app.models.enums import RolUsuario, TipoDocumento, TipoVehiculo  # noqa: E402
from app.models.usuario import Usuario  # noqa: E402
from app.models.vehiculo import Vehiculo  # noqa: E402
from tests.conftest import RAIZ  # noqa: E402

ROL_APP = "parqueadero_app"
ANTES = "0002_moto_electrica"


# Corre la sentencia con la app y comprueba que Postgres la niega por permisos.
def _negado(sql: str) -> None:
    with SessionLocal() as db:
        with pytest.raises(ProgrammingError) as error:
            db.execute(text(sql))
        db.rollback()
    assert isinstance(error.value.orig, InsufficientPrivilege)


def test_la_app_no_es_la_duena_de_la_base():
    with SessionLocal() as db:
        assert db.execute(text("SELECT current_user")).scalar() == ROL_APP
        assert db.execute(text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")).scalar() is False


def test_la_app_no_cambia_la_bitacora():
    _negado("UPDATE auditoria_identidad SET motivo = motivo WHERE false")


def test_la_app_no_borra_la_bitacora():
    _negado("DELETE FROM auditoria_identidad WHERE false")


def test_la_app_no_escribe_en_alembic_version():
    _negado("INSERT INTO alembic_version (version_num) VALUES ('9999_falsa')")


def test_la_app_no_cambia_la_version_de_las_migraciones():
    _negado("UPDATE alembic_version SET version_num = version_num")


def test_la_app_crea_usuarios_y_vehiculos_y_borra_documentos():
    sufijo = uuid.uuid4().hex[:8]
    with SessionLocal() as db:
        usuario = Usuario(
            nombre_completo="Permiso Prueba",
            correo_institucional=f"permisos-{sufijo}@ufps.edu.co",
            documento_identidad=f"PE{sufijo}",
            rol=RolUsuario.ESTUDIANTE,
            hashed_password=hashear_password("una-password"),
        )
        db.add(usuario)
        db.flush()
        vehiculo = Vehiculo(placa="PER" + str(uuid.uuid4().int)[:2], tipo_vehiculo=TipoVehiculo.MOTO, usuario_id=usuario.id)
        db.add(vehiculo)
        db.flush()
        documento = Documento(
            usuario_id=usuario.id,
            vehiculo_id=vehiculo.id,
            tipo=TipoDocumento.TARJETA_PROPIEDAD,
            ruta_archivo=f"permisos/{sufijo}.pdf",
            content_type="application/pdf",
            tamano_bytes=10,
        )
        db.add(documento)
        db.commit()
        usuario.nombre_completo = "Permiso Prueba Cambiado"
        db.delete(documento)
        db.commit()
        documento_id = documento.id
        assert db.get(Documento, documento_id) is None
        assert db.get(Usuario, usuario.id).nombre_completo == "Permiso Prueba Cambiado"


# --- Migracion 0003_rol_de_la_app ---


@pytest.fixture
def configuracion():
    """Configuracion de Alembic. Al terminar, la base vuelve a la ultima migracion aunque el test falle a medias."""
    configuracion = Config(str(RAIZ / "alembic.ini"))
    configuracion.set_main_option("script_location", str(RAIZ / "alembic"))
    engine.dispose()
    engine_dueno.dispose()
    yield configuracion
    engine.dispose()
    engine_dueno.dispose()
    command.upgrade(configuracion, "head")


# Con el dueno: por debajo de la 0003 la app no puede leer ni alembic_version.
def _escalares(sql: str, **parametros):
    with engine_dueno.connect() as conexion:
        return conexion.execute(text(sql), parametros).scalars().all()


def _permisos():
    esperados = {
        ("usuarios", "INSERT"): True,
        ("usuarios", "UPDATE"): True,
        ("vehiculos", "INSERT"): True,
        ("documentos", "DELETE"): True,
        ("auditoria_identidad", "SELECT"): True,
        ("auditoria_identidad", "INSERT"): True,
        ("auditoria_identidad", "UPDATE"): False,
        ("auditoria_identidad", "DELETE"): False,
        ("alembic_version", "SELECT"): True,
        ("alembic_version", "INSERT"): False,
        ("alembic_version", "UPDATE"): False,
    }
    reales = {
        (tabla, permiso): _escalares(
            "SELECT has_table_privilege(:rol, CAST(:tabla AS regclass), :permiso)", rol=ROL_APP, tabla=tabla, permiso=permiso
        )[0]
        for tabla, permiso in esperados
    }
    return reales, esperados


def test_0003_da_y_quita_los_permisos_del_rol_y_falla_sin_su_clave(configuracion, monkeypatch):
    reales, esperados = _permisos()
    assert reales == esperados

    command.downgrade(configuracion, ANTES)
    engine_dueno.dispose()
    reales, _ = _permisos()
    assert not any(reales.values())
    assert _escalares("SELECT count(*) FROM pg_roles WHERE rolname = :rol", rol=ROL_APP) == [1]  # el rol no se borra

    command.upgrade(configuracion, "0003_rol_de_la_app")
    engine_dueno.dispose()
    reales, esperados = _permisos()
    assert reales == esperados

    command.downgrade(configuracion, ANTES)
    engine_dueno.dispose()
    clave = os.environ["POSTGRES_APP_PASSWORD"]
    monkeypatch.delenv("POSTGRES_APP_PASSWORD")
    try:
        with pytest.raises(RuntimeError, match="Falta POSTGRES_APP_PASSWORD"):
            command.upgrade(configuracion, "head")
        engine_dueno.dispose()
        assert _escalares("SELECT version_num FROM alembic_version") == [ANTES]
    finally:
        os.environ["POSTGRES_APP_PASSWORD"] = clave
