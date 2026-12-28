import pytest
from django.db import transaction

from empresa import cola


@pytest.fixture(autouse=True)
def avisos_en_el_momento(request, settings, monkeypatch):
    """En las pruebas los avisos se mandan en el momento, para poder revisarlos.

    pytest-django envuelve cada prueba en una transacción que nunca se
    confirma, así que lo que espera al commit se corre de inmediato. Las
    pruebas con transaction=True sí confirman y usan el camino real.
    """
    settings.AVISOS_EN_SEGUNDO_PLANO = False
    settings.TELEGRAM_BOT_TOKEN = ""
    settings.TELEGRAM_CHAT_ID = ""
    marca = request.node.get_closest_marker("django_db")
    if not (marca and marca.kwargs.get("transaction")):
        monkeypatch.setattr(
            transaction, "on_commit", lambda funcion, using=None, robust=False: funcion()
        )
    cola.quitar_pausas()
    yield
    cola.quitar_pausas()
