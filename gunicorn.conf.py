"""Gunicorn lee este archivo solo, sin cambiar el Procfile.

Cada proceso web atiende también la cola de avisos (ver empresa/cola.py). Así
los pendientes salen aunque nadie visite el sitio, y no hace falta pagar un
proceso aparte.
"""


def post_worker_init(worker):
    from empresa import cola

    cola.iniciar()


def worker_exit(server, worker):
    from empresa import cola

    cola.detener()
