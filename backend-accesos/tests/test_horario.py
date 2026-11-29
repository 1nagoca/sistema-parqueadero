"""Horario de las entradas (RN-11): solo se registran de lunes a sabado, de 05:45 a 22:00 en hora
de Colombia (normales y de visitante), el domingo esta cerrado y las salidas se registran siempre.
El momento lo fija ``hora_fija`` de conftest; los dobles de parqueadero e identidad vienen de
test_accesos."""

import os
import uuid
from datetime import date, datetime, timezone

import pytest

if not os.environ.get("DATABASE_URL"):
    pytest.skip("requiere DATABASE_URL de una BD de pruebas", allow_module_level=True)

from app.core.config import Settings, settings  # noqa: E402
from app.services.acceso_service import parqueadero_abierto  # noqa: E402
from test_accesos import (  # noqa: E402, F401
    _accesos_abiertos,
    _entrada_visitante,
    admin,
    client,
    identidad,
    parqueadero,
)

API = settings.API_V1_PREFIX
CERRADO = "El parqueadero está cerrado: las entradas se registran de lunes a sábado, de 05:45 a 22:00"

JUEVES = date(2099, 1, 15)
SABADO = date(2099, 1, 17)
DOMINGO = date(2099, 1, 18)
LUNES = date(2099, 1, 19)


def _entrada_normal(client, admin, vehiculo_id):
    return client.post(
        f"{API}/accesos/entrada",
        headers=admin,
        json={"vehiculo_id": vehiculo_id, "zona_id": str(uuid.uuid4()), "espacio_id": str(uuid.uuid4())},
    )


@pytest.mark.parametrize(
    ("dia", "hora", "minuto"),
    [
        (JUEVES, 5, 44),
        (JUEVES, 22, 0),
        (SABADO, 5, 44),
        (SABADO, 22, 0),
        (DOMINGO, 5, 45),
        (DOMINGO, 12, 0),
        (DOMINGO, 21, 59),
        (LUNES, 5, 44),
    ],
)
def test_fuera_de_horario_no_entra_nadie(client, admin, parqueadero, identidad, hora_fija, dia, hora, minuto):
    visitante = identidad.vehiculo()
    moto = identidad.vehiculo(prefijo="MOT", propietario_estado="aprobado")
    hora_fija(hora, minuto, dia)

    for r in (_entrada_visitante(client, admin, visitante["id"]), _entrada_normal(client, admin, moto["id"])):
        assert r.status_code == 409, r.text
        assert r.json()["detail"] == CERRADO

    assert parqueadero.movimientos == []  # no se toco el cupo
    assert _accesos_abiertos(visitante["id"]) == 0
    assert _accesos_abiertos(moto["id"]) == 0


@pytest.mark.parametrize(
    ("dia", "hora", "minuto"),
    [(JUEVES, 5, 45), (JUEVES, 21, 59), (SABADO, 5, 45), (SABADO, 21, 59), (LUNES, 5, 45)],
)
def test_en_horario_se_registra_la_entrada(client, admin, parqueadero, identidad, hora_fija, dia, hora, minuto):
    visitante = identidad.vehiculo()
    moto = identidad.vehiculo(prefijo="MOT", propietario_estado="aprobado")
    hora_fija(hora, minuto, dia)

    for r in (_entrada_visitante(client, admin, visitante["id"]), _entrada_normal(client, admin, moto["id"])):
        assert r.status_code == 201, r.text
    assert parqueadero.movimientos == ["ocupar", "ocupar"]


@pytest.mark.parametrize(("dia", "hora"), [(JUEVES, 22), (DOMINGO, 12)])
def test_el_visitante_que_vuelve_tampoco_entra_si_esta_cerrado(
    client, admin, parqueadero, identidad, hora_fija, dia, hora
):
    # entra y sale con el parqueadero abierto: su salida es de hace un momento, dentro de la hora de RN-03
    moto = identidad.vehiculo()
    acceso = _entrada_visitante(client, admin, moto["id"])
    assert acceso.status_code == 201, acceso.text
    assert client.post(f"{API}/accesos/{acceso.json()['id']}/salida", headers=admin).status_code == 200

    hora_fija(hora, 0, dia)
    r = _entrada_normal(client, admin, moto["id"])
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == CERRADO
    assert parqueadero.movimientos == ["ocupar", "liberar"]  # solo la entrada y la salida anteriores
    assert _accesos_abiertos(moto["id"]) == 0


@pytest.mark.parametrize(("dia", "hora"), [(JUEVES, 23), (DOMINGO, 12)])
def test_la_salida_se_registra_aunque_este_cerrado(client, admin, parqueadero, identidad, hora_fija, dia, hora):
    vehiculo = identidad.vehiculo()
    r = _entrada_visitante(client, admin, vehiculo["id"])
    assert r.status_code == 201, r.text

    hora_fija(hora, 0, dia)
    salida = client.post(f"{API}/accesos/{r.json()['id']}/salida", headers=admin)
    assert salida.status_code == 200, salida.text
    assert parqueadero.movimientos == ["ocupar", "liberar"]


@pytest.mark.parametrize(("dia", "hora"), [(JUEVES, 23), (DOMINGO, 12)])
def test_sin_restriccion_se_registra_a_cualquier_hora_y_dia(
    client, admin, parqueadero, identidad, hora_fija, monkeypatch, dia, hora
):
    vehiculo = identidad.vehiculo()
    monkeypatch.setattr(settings, "HORARIO_RESTRINGIDO", False)
    hora_fija(hora, 0, dia)
    r = _entrada_visitante(client, admin, vehiculo["id"])
    assert r.status_code == 201, r.text


@pytest.mark.parametrize(("dia", "hora"), [(JUEVES, 23), (DOMINGO, 12)])
def test_el_horario_se_revisa_antes_que_identidad(client, admin, parqueadero, identidad, hora_fija, dia, hora):
    vehiculo = identidad.vehiculo()
    identidad.caida = True
    hora_fija(hora, 0, dia)
    r = _entrada_visitante(client, admin, vehiculo["id"])
    assert r.status_code == 409, r.text  # no 503: ni siquiera se pregunto a identidad
    assert r.json()["detail"] == CERRADO
    assert parqueadero.movimientos == []


@pytest.mark.parametrize(
    ("ahora", "abierto"),
    [
        (datetime(2099, 1, 18, 2, 0, tzinfo=timezone.utc), True),  # sabado a las 21:00 en Colombia
        (datetime(2099, 1, 19, 2, 0, tzinfo=timezone.utc), False),  # domingo a las 21:00
        (datetime(2099, 1, 19, 4, 0, tzinfo=timezone.utc), False),  # domingo a las 23:00
    ],
)
def test_el_dia_y_la_hora_son_los_de_colombia_y_no_los_de_utc(ahora, abierto):
    assert parqueadero_abierto(ahora) is abierto


def test_por_defecto_las_entradas_tienen_horario():
    # El horario de las entradas esta activo en el codigo: docker-compose.yml no pasa ninguna variable HORARIO_*.
    assert Settings.model_fields["HORARIO_RESTRINGIDO"].default is True
