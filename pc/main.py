from mqtt_broker import Mqtt_listener
import senko_pc
import config
import logging
import os
import sys


logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

def main():
    logger.info("Iniciando servicio pc-auto")
    configs = config.Configs()
    OTA_pc = senko_pc.Senko(
        user = configs._user,
        repo = configs._repo,
        branch = configs._branch, 
        files = configs._files,
        working_dir = configs._working_dir
        )

    if configs.get_status():
        logger.info("Comprobando actualizaciones OTA")
        if OTA_pc.update():
            logger.info("Nueva version instalada; reiniciando el proceso")
            os.execv(sys.executable, [sys.executable] + sys.argv)
        else:
            logger.info("El software esta actualizado")
    else:
        logger.info("Actualizaciones OTA deshabilitadas")

    listener = Mqtt_listener(broker="localhost",client_id="pc-auto")
    logger.info("Iniciando listener MQTT")
    listener.start()


if __name__ == "__main__":
    main()


