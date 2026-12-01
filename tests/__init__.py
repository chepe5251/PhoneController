import logging

# Los avisos que las pruebas provocan a proposito no deben ensuciar la salida
logging.getLogger("phonecontroller").addHandler(logging.NullHandler())
logging.getLogger("phonecontroller").propagate = False
