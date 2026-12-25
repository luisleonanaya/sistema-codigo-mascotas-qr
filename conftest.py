import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def avisos_sin_hilos(settings):
    """En las pruebas los avisos se mandan en el momento, para poder revisarlos."""
    settings.AVISOS_EN_SEGUNDO_PLANO = False
    settings.TELEGRAM_BOT_TOKEN = ""
    settings.TELEGRAM_CHAT_ID = ""
    cache.clear()
    yield
    cache.clear()
