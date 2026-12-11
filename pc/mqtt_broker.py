import logging
import subprocess
import threading
import paho.mqtt.client as mqtt


logger = logging.getLogger(__name__)


class Mqtt_listener:
    def __init__(
        self,
        broker="localhost",
        client_id="pc-auto",
        topic_cmd="pc/pc-auto/cmd",
        topic_status="pc/pc-auto/status",
        topic_resp="pc/pc-auto/resp",
        port=1883,
        keepalive=60,):
        
        self.broker = broker
        self.client_id = client_id
        self.topic_cmd = topic_cmd
        self.topic_status = topic_status
        self.topic_resp = topic_resp
        self.port = port
        self.keepalive = keepalive
        self.shutdown_requested = False

        self.client = mqtt.Client(client_id=self.client_id)
        self.client.on_connect = self.on_connect
        self.client.on_disconnect = self.on_disconnect
        self.client.on_message = self.on_message

        self.client.will_set(self.topic_status, "offline", retain=True)

    def on_connect(self, client, userdata, flags, rc):
        if rc == 0:
            client.subscribe(self.topic_cmd, qos=1)
            client.publish(self.topic_status, "pc online", retain=True)
            logger.info(
                "Conexion MQTT establecida; suscripto a %s",
                self.topic_cmd,
            )
        else:
            logger.error("Error de conexion MQTT: codigo=%s", rc)

    def on_disconnect(self, client, userdata, rc):
        if rc == 0:
            logger.info("Conexion MQTT cerrada")
        else:
            logger.warning("Conexion MQTT perdida: codigo=%s", rc)

    def on_message(self, client, userdata, msg):
        try:
            payload = msg.payload.decode().strip()
        except UnicodeDecodeError:
            logger.exception("Mensaje MQTT descartado: payload no valido")
            return

        if payload == "shutdown":
            if self.shutdown_requested:
                logger.warning("Comando shutdown duplicado ignorado")
                return

            self.shutdown_requested = True
            logger.warning("Comando MQTT recibido: shutdown")
            client.publish(
                self.topic_resp,
                "apagando",
                qos=1,
                retain=False,
            )
            logger.info("Respuesta MQTT publicada: apagando")
            threading.Timer(2, self._shutdown_pc).start()
        
        elif payload == "ping":
            logger.info("Comando MQTT recibido: ping")
            client.publish(self.topic_resp, "pong", qos=1, retain=False)
            logger.info("Respuesta MQTT publicada: pong")
        elif payload == "status":
            logger.info("Comando MQTT recibido: status")
            client.publish(self.topic_resp, "encendida", qos=1, retain=False)
            logger.info("Respuesta MQTT publicada: encendida")
        else:
            logger.warning("Comando MQTT desconocido recibido")

    def _shutdown_pc(self):
        try:
            subprocess.run(
                ["/usr/sbin/shutdown", "-h", "now"],
                check=True,
            )
            logger.info("Orden de apagado ejecutada")
        except subprocess.CalledProcessError as e:
            self.shutdown_requested = False
            logger.exception("Error ejecutando apagado: %r", e)

    def start(self):
        logger.info(
            "Conectando a MQTT broker=%s port=%s client_id=%s",
            self.broker,
            self.port,
            self.client_id,
        )
        try:
            self.client.connect(self.broker, self.port, self.keepalive)
            self.client.loop_forever()
        except Exception:
            logger.exception("El listener MQTT finalizo por un error")
            raise
